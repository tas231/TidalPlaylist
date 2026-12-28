"""Plex Media Server / Plexamp API Client for audio playlists and local music library matching."""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import random
import re
import threading
import unicodedata
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import requests

from tidal_manager.config import PLEX_SESSION_FILE

logger = logging.getLogger(__name__)

PLEX_TV_API_V2 = "https://plex.tv/api/v2"
PLEX_APP_AUTH_BASE = "https://app.plex.tv/auth"


class PlexError(Exception):
    """Base exception for Plex client errors."""
    pass


class PlexAuthError(PlexError):
    """Authentication or server connection error."""
    pass


class PlexClient:
    """Manages Plex Media Server authentication, server discovery, and audio playlist operations."""

    def __init__(self, session_file: Optional[Path] = None):
        self.session_file = session_file or PLEX_SESSION_FILE
        self.client_identifier: str = str(uuid.uuid4())
        self.account_token: Optional[str] = None
        self.server_url: Optional[str] = None
        self.server_token: Optional[str] = None
        self.server_name: Optional[str] = None
        self.machine_id: Optional[str] = None
        self.music_section_id: Optional[str] = None
        self.user_info: Optional[Dict[str, Any]] = None
        self.servers: List[Dict[str, Any]] = []
        self._pending_pin: Optional[Dict[str, Any]] = None
        self._thread_local = threading.local()

        self.load_session()

    def _get_http_session(self) -> requests.Session:
        """Return a thread-local requests.Session so parallel batch workers safely reuse TCP Keep-Alive connections."""
        sess = getattr(self._thread_local, "session", None)
        if sess is None:
            sess = requests.Session()
            self._thread_local.session = sess
        return sess

    # -------------------------------------------------------------------------
    # Session Persistence & Headers
    # -------------------------------------------------------------------------

    def _plex_headers(self, token: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Plex-Product": "TIDAL Playlist Manager",
            "X-Plex-Version": "1.7.0",
            "X-Plex-Client-Identifier": self.client_identifier,
            "X-Plex-Platform": "Web",
            "X-Plex-Device": "Desktop",
            "X-Plex-Device-Name": "TIDAL Playlist Manager",
        }
        tok = token or self.server_token or self.account_token
        if tok:
            headers["X-Plex-Token"] = tok
        return headers

    def load_session(self) -> bool:
        """Load Plex server connection and token from local JSON file."""
        if not self.session_file.exists():
            return False
        try:
            data = json.loads(self.session_file.read_text(encoding="utf-8"))
            self.client_identifier = data.get("client_identifier") or self.client_identifier
            self.account_token = data.get("account_token")
            self.server_url = data.get("server_url")
            self.server_token = data.get("server_token")
            self.server_name = data.get("server_name")
            self.machine_id = data.get("machine_id")
            self.music_section_id = data.get("music_section_id")
            self.user_info = data.get("user_info")
            self.servers = data.get("servers") or []
            return self.is_authenticated()
        except Exception as e:
            logger.warning(f"Failed to load Plex session: {e}")
            return False

    def save_session(self) -> None:
        """Save Plex configuration and tokens with strict 0600 permissions."""
        data = {
            "client_identifier": self.client_identifier,
            "account_token": self.account_token,
            "server_url": self.server_url,
            "server_token": self.server_token,
            "server_name": self.server_name,
            "machine_id": self.machine_id,
            "music_section_id": self.music_section_id,
            "user_info": self.user_info,
            "servers": self.servers,
        }
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.session_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(self.session_file, 0o600)
        except Exception:
            pass

    def is_authenticated(self) -> bool:
        """Return True if connected to a Plex Media Server with a valid URL and token."""
        return bool(self.server_url and (self.server_token or self.account_token))

    def logout(self) -> None:
        """Disconnect Plex server and clear local session."""
        self.account_token = None
        self.server_url = None
        self.server_token = None
        self.server_name = None
        self.machine_id = None
        self.music_section_id = None
        self.user_info = None
        self.servers = []
        self._pending_pin = None
        if self.session_file.exists():
            try:
                self.session_file.unlink()
            except Exception:
                pass

    # -------------------------------------------------------------------------
    # Authentication: OAuth PIN Flow & Direct Manual Connection
    # -------------------------------------------------------------------------

    def start_pin_login(self) -> Dict[str, Any]:
        """Start 1-Click Plex OAuth PIN flow via plex.tv/api/v2/pins."""
        resp = requests.post(
            f"{PLEX_TV_API_V2}/pins",
            params={"strong": "true"},
            headers=self._plex_headers(token=""),
            timeout=12,
        )
        if not resp.ok:
            raise PlexAuthError(f"Failed to request Plex login PIN ({resp.status_code}): {resp.text}")

        data = resp.json()
        pin_id = data.get("id")
        code = data.get("code")
        if not pin_id or not code:
            raise PlexAuthError("Invalid PIN response from plex.tv")

        query = urllib.parse.urlencode({
            "clientID": self.client_identifier,
            "code": code,
            "context[device][product]": "TIDAL Playlist Manager",
        })
        auth_url = f"{PLEX_APP_AUTH_BASE}#?{query}"

        self._pending_pin = {"id": pin_id, "code": code}
        self.save_session()
        return {
            "pin_id": pin_id,
            "code": code,
            "auth_url": auth_url,
        }

    def poll_pin_login(self, pin_id: Optional[int] = None) -> Dict[str, Any]:
        """Poll Plex PIN status; once approved, discover Plex Media Servers and connect."""
        target_id = pin_id or (self._pending_pin or {}).get("id")
        if not target_id:
            raise PlexAuthError("No pending Plex login PIN found.")

        params: Dict[str, Any] = {}
        if self._pending_pin and self._pending_pin.get("id") == target_id and self._pending_pin.get("code"):
            params["code"] = self._pending_pin["code"]

        resp = requests.get(
            f"{PLEX_TV_API_V2}/pins/{target_id}",
            params=params,
            headers=self._plex_headers(token=""),
            timeout=10,
        )
        if not resp.ok:
            raise PlexAuthError(f"Failed to poll Plex PIN ({resp.status_code})")

        data = resp.json()
        auth_token = data.get("authToken")
        if not auth_token:
            return {"status": "pending", "authenticated": False}

        self.account_token = auth_token
        self._pending_pin = None
        self._fetch_plex_tv_user(auth_token)
        servers = self.discover_servers(auth_token)
        self.servers = servers

        if not servers:
            self.save_session()
            return {
                "status": "no_servers",
                "authenticated": False,
                "message": "Signed in to Plex, but no Plex Media Server was found on this account. You can connect manually via Server URL + Token.",
            }

        # Try connecting to the first reachable server
        connected_err = None
        for srv in servers:
            try:
                self._connect_discovered_server(srv)
                return {
                    "status": "authenticated",
                    "authenticated": True,
                    "server_name": self.server_name,
                    "server_url": self.server_url,
                    "user": self.user_info,
                    "servers": self._public_servers_list(),
                }
            except Exception as e:
                connected_err = str(e)

        self.save_session()
        return {
            "status": "unreachable",
            "authenticated": False,
            "servers": self._public_servers_list(),
            "message": f"Found {len(servers)} Plex server(s), but could not reach them directly ({connected_err}). Try entering your local Server URL manually.",
        }

    def _fetch_plex_tv_user(self, token: str) -> Optional[Dict[str, Any]]:
        """Fetch Plex account username/email from plex.tv (optional, non-fatal offline)."""
        try:
            resp = requests.get(
                f"{PLEX_TV_API_V2}/user",
                headers=self._plex_headers(token=token),
                timeout=8,
            )
            if resp.ok:
                u = resp.json()
                self.user_info = {
                    "id": str(u.get("id") or ""),
                    "username": u.get("username") or u.get("title") or u.get("email") or "Plex User",
                    "email": u.get("email") or "",
                    "thumb": u.get("thumb") or "",
                }
                return self.user_info
        except Exception as e:
            logger.debug(f"Could not fetch plex.tv profile: {e}")
        return None

    def discover_servers(self, token: Optional[str] = None) -> List[Dict[str, Any]]:
        """Discover Plex Media Servers linked to the user's Plex account."""
        tok = token or self.account_token
        if not tok:
            return []

        resp = requests.get(
            f"{PLEX_TV_API_V2}/resources",
            params={"includeHttps": "1", "includeRelay": "1"},
            headers=self._plex_headers(token=tok),
            timeout=12,
        )
        if not resp.ok:
            raise PlexAuthError(f"Failed to discover Plex servers ({resp.status_code})")

        resources = resp.json()
        servers: List[Dict[str, Any]] = []
        for res in resources:
            provides = res.get("provides") or ""
            if "server" not in provides.split(","):
                continue

            raw_conns = res.get("connections") or []
            candidate_uris: List[str] = []

            # Order: 1) local direct IP http, 2) local uri, 3) remote non-relay, 4) relay
            local_conns = [c for c in raw_conns if c.get("local") and not c.get("relay")]
            remote_conns = [c for c in raw_conns if not c.get("local") and not c.get("relay")]
            relay_conns = [c for c in raw_conns if c.get("relay")]

            for c in local_conns:
                addr = c.get("address")
                port = c.get("port")
                if addr and port:
                    direct_http = f"http://{addr}:{port}"
                    if direct_http not in candidate_uris:
                        candidate_uris.append(direct_http)
                uri = (c.get("uri") or "").rstrip("/")
                if uri and uri not in candidate_uris:
                    candidate_uris.append(uri)

            for c in remote_conns + relay_conns:
                uri = (c.get("uri") or "").rstrip("/")
                if uri and uri not in candidate_uris:
                    candidate_uris.append(uri)

            servers.append({
                "name": res.get("name") or "Plex Media Server",
                "machine_id": res.get("clientIdentifier") or "",
                "access_token": res.get("accessToken") or tok,
                "owned": bool(res.get("owned", True)),
                "candidate_uris": candidate_uris,
            })

        # Prefer owned servers first
        servers.sort(key=lambda s: (not s["owned"], s["name"].lower()))
        return servers

    def _connect_discovered_server(self, srv: Dict[str, Any]) -> None:
        """Probe candidate URIs of a discovered server and lock in the fastest working URL."""
        srv_token = srv.get("access_token") or self.account_token
        if not srv_token:
            raise PlexAuthError("Missing access token for Plex server")

        last_err = "No connection URIs available"
        for uri in srv.get("candidate_uris") or []:
            try:
                info = self._probe_server(uri, srv_token, timeout=3.0)
                self.server_url = uri.rstrip("/")
                self.server_token = srv_token
                self.server_name = info.get("friendlyName") or srv.get("name") or "Plex Server"
                self.machine_id = info.get("machineIdentifier") or srv.get("machine_id") or ""
                self.music_section_id = None
                self.save_session()
                return
            except Exception as e:
                last_err = str(e)

        raise PlexAuthError(f"Could not connect to '{srv.get('name')}': {last_err}")

    def _probe_server(self, base_url: str, token: str, timeout: float = 6.0) -> Dict[str, Any]:
        """Verify connection to a Plex Media Server URL and return root MediaContainer."""
        clean_url = self._normalize_server_url(base_url)
        resp = requests.get(
            f"{clean_url}/",
            headers=self._plex_headers(token=token),
            timeout=timeout,
        )
        if resp.status_code == 401:
            raise PlexAuthError("Invalid X-Plex-Token (401 Unauthorized).")
        if not resp.ok:
            raise PlexAuthError(f"Plex server returned HTTP {resp.status_code}.")

        data = resp.json()
        mc = data.get("MediaContainer", data)
        if not mc.get("machineIdentifier"):
            # Fallback check on /identity
            id_resp = requests.get(
                f"{clean_url}/identity",
                headers=self._plex_headers(token=token),
                timeout=timeout,
            )
            if id_resp.ok:
                id_mc = id_resp.json().get("MediaContainer", {})
                mc["machineIdentifier"] = id_mc.get("machineIdentifier", "")
        return mc

    def _normalize_server_url(self, url: str) -> str:
        clean = (url or "").strip().rstrip("/")
        if not clean:
            raise PlexError("Plex Server URL cannot be empty.")
        if not clean.startswith("http://") and not clean.startswith("https://"):
            clean = f"http://{clean}"
        parsed = urllib.parse.urlparse(clean)
        if not parsed.port and parsed.scheme == "http" and parsed.hostname:
            # Default to port 32400 if user typed just an IP/hostname like 192.168.1.50
            clean = f"{parsed.scheme}://{parsed.hostname}:32400{parsed.path}"
        return clean.rstrip("/")

    def connect_manual(self, server_url: str, token: str) -> Dict[str, Any]:
        """Connect directly to a Plex Media Server using its URL and X-Plex-Token."""
        clean_url = self._normalize_server_url(server_url)
        clean_token = (token or "").strip()
        if not clean_token:
            raise PlexAuthError("X-Plex-Token cannot be empty.")

        mc = self._probe_server(clean_url, clean_token, timeout=8.0)
        self.server_url = clean_url
        self.server_token = clean_token
        self.server_name = mc.get("friendlyName") or "Plex Media Server"
        self.machine_id = mc.get("machineIdentifier") or ""
        self.music_section_id = None

        if not self._fetch_plex_tv_user(clean_token):
            self.user_info = {
                "id": self.machine_id or "local",
                "username": self.server_name,
                "email": "",
                "thumb": "",
            }

        # Keep in servers list if not already present
        if not any(s.get("machine_id") == self.machine_id for s in self.servers):
            self.servers.append({
                "name": self.server_name,
                "machine_id": self.machine_id,
                "access_token": clean_token,
                "owned": True,
                "candidate_uris": [clean_url],
            })

        self.save_session()
        return {
            "authenticated": True,
            "server_name": self.server_name,
            "server_url": self.server_url,
            "machine_id": self.machine_id,
            "user": self.user_info,
        }

    def select_server(self, machine_id: str) -> Dict[str, Any]:
        """Switch active Plex Media Server among discovered servers."""
        target = next((s for s in self.servers if s.get("machine_id") == machine_id), None)
        if not target:
            raise PlexError(f"Plex server '{machine_id}' not found in discovered servers.")
        self._connect_discovered_server(target)
        return {
            "authenticated": True,
            "server_name": self.server_name,
            "server_url": self.server_url,
            "machine_id": self.machine_id,
        }

    def set_music_section(self, section_id: Optional[str]) -> None:
        """Select a preferred music library section ID (or None/empty for all music libraries)."""
        self.music_section_id = (section_id or "").strip() or None
        self.save_session()

    def _public_servers_list(self) -> List[Dict[str, Any]]:
        """Return sanitized list of discovered servers without exposing tokens."""
        return [
            {
                "name": s.get("name"),
                "machine_id": s.get("machine_id"),
                "owned": s.get("owned", True),
                "active": s.get("machine_id") == self.machine_id,
            }
            for s in self.servers
        ]

    # -------------------------------------------------------------------------
    # Core HTTP Helper & Music Sections
    # -------------------------------------------------------------------------

    def _request(self, method: str, endpoint: str, **kwargs) -> requests.Response:
        """Make an authenticated HTTP request to the active Plex Media Server."""
        if not self.is_authenticated() or not self.server_url:
            raise PlexAuthError("Not connected to a Plex Media Server.")

        url = endpoint if endpoint.startswith("http") else f"{self.server_url}{endpoint}"
        headers = kwargs.pop("headers", {})
        full_headers = {**self._plex_headers(), **headers}
        timeout = kwargs.pop("timeout", 15)

        resp = self._get_http_session().request(method, url, headers=full_headers, timeout=timeout, **kwargs)
        if resp.status_code == 401:
            raise PlexAuthError("Plex session unauthorized (401). Please reconnect your Plex server.")
        if resp.status_code == 404:
            raise PlexError(f"Plex item or playlist not found (404): {endpoint}")
        if not resp.ok:
            raw_text = re.sub(r"<[^>]+>", " ", resp.text or "")
            clean_detail = " ".join(raw_text.split())[:200] or f"HTTP {resp.status_code}"
            raise PlexError(f"Plex API error ({resp.status_code}): {clean_detail}")
        return resp

    def _ensure_machine_id(self) -> str:
        """Ensure machineIdentifier is populated for server:// playlist item URIs."""
        if self.machine_id:
            return self.machine_id
        resp = self._request("GET", "/")
        mc = resp.json().get("MediaContainer", {})
        self.machine_id = mc.get("machineIdentifier") or ""
        if self.machine_id:
            self.save_session()
        if not self.machine_id:
            raise PlexError("Could not determine Plex server machineIdentifier.")
        return self.machine_id

    def _build_metadata_uri(self, rating_keys: Sequence[str]) -> str:
        """Build Plex library metadata URI for one or more track ratingKeys."""
        mid = self._ensure_machine_id()
        joined = ",".join(str(k).strip() for k in rating_keys if str(k).strip())
        return f"server://{mid}/com.plexapp.plugins.library/library/metadata/{joined}"

    def list_music_sections(self) -> List[Dict[str, Any]]:
        """Return all audio/music library sections on the Plex Media Server."""
        resp = self._request("GET", "/library/sections")
        dirs = resp.json().get("MediaContainer", {}).get("Directory", [])
        sections = []
        for d in dirs:
            if d.get("type") == "artist":
                sections.append({
                    "id": str(d.get("key")),
                    "title": d.get("title") or "Music",
                })
        return sections

    def _thumb_proxy_url(self, thumb_path: Optional[str]) -> str:
        """Convert internal Plex thumb path into local proxy URL (keeps token private)."""
        if not thumb_path:
            return ""
        if thumb_path.startswith("http://") or thumb_path.startswith("https://"):
            return thumb_path
        return f"/api/plex/thumb?path={urllib.parse.quote(thumb_path)}"

    def _format_duration_total(self, duration_sec: int) -> str:
        hrs = duration_sec // 3600
        mins = (duration_sec % 3600) // 60
        if hrs > 0:
            return f"{hrs} hr {mins} min"
        return f"{mins} min"

    def _extract_audio_quality(self, item: Dict[str, Any]) -> Tuple[str, int]:
        """Extract human-readable audio quality badge and numeric quality score from Plex Media list."""
        media_list = item.get("Media") or []
        if not media_list:
            return "", 0

        best_label = ""
        best_score = -1
        lossless_codecs = {"flac", "alac", "wav", "pcm", "aiff", "aif", "dsd", "dff", "dsf", "ape", "wv"}
        modern_lossy = {"opus", "aac", "vorbis", "ogg"}

        for m in media_list:
            codec = str(m.get("audioCodec") or m.get("container") or "").lower().strip()
            container = str(m.get("container") or "").lower().strip()
            raw_br = m.get("bitrate")
            try:
                bitrate = int(raw_br) if raw_br is not None else 0
            except (TypeError, ValueError):
                bitrate = 0

            effective_codec = codec if codec else container
            if effective_codec in lossless_codecs or container in lossless_codecs:
                disp_codec = (effective_codec if effective_codec in lossless_codecs else container).upper()
                score = 5000 + (bitrate if bitrate > 0 else 1000)
                label = f"{disp_codec} {bitrate}k" if bitrate >= 1500 else disp_codec
            elif effective_codec:
                disp_codec = "OGG" if effective_codec == "vorbis" else effective_codec.upper()
                bonus = 35 if effective_codec in modern_lossy else 0
                score = (bitrate if bitrate > 0 else 160) + bonus
                label = f"{disp_codec} {bitrate}k" if bitrate > 0 else disp_codec
            else:
                score = bitrate
                label = f"{bitrate}k" if bitrate > 0 else ""

            if score > best_score:
                best_score = score
                best_label = label

        return best_label, max(0, best_score)

    _GENERIC_ALBUM_ARTISTS = {
        "various artists",
        "various",
        "va",
        "v.a.",
        "verschiedene künstler",
        "verschiedene kuenstler",
        "diverse",
        "diverse interpreten",
        "sampler",
        "soundtrack",
        "original soundtrack",
        "original motion picture soundtrack",
        "ost",
        "unknown artist",
        "[unknown artist]",
    }

    def _extract_filename_artist(self, item: Dict[str, Any], track_title: str) -> str:
        """Fallback: extract artist from '01 - Artist - Title.flac' when tags lack track artist on compilations."""
        try:
            media_list = item.get("Media") or []
            for m in media_list:
                for p in m.get("Part") or []:
                    fpath = p.get("file") or ""
                    if not fpath:
                        continue
                    stem = os.path.splitext(os.path.basename(fpath))[0].strip()
                    # Strip leading track/disc numbers like "01 - ", "1-04. ", "05_"
                    stem = re.sub(r"^\d{1,2}(?:[-.]\d{1,3})?\s*[-._\s]\s*", "", stem).strip()
                    if " - " in stem:
                        left, right = [x.strip() for x in stem.split(" - ", 1)]
                        if left and right and left.lower() != (track_title or "").strip().lower():
                            return left
        except Exception:
            pass
        return ""

    def _resolve_plex_artists(self, item: Dict[str, Any]) -> Tuple[str, List[str]]:
        """
        Resolve display artist and all searchable artist candidates from Plex track metadata.
        Note:
        - `originalTitle` is often empty on standard albums (where `grandparentTitle` holds Artist / Album Artist),
          or on cover albums may hold ID3 TOPE (original songwriter/performer) while `grandparentTitle` is the actual artist.
        - On Various Artists compilations, `grandparentTitle` is 'Various Artists' and `originalTitle` (or filename) holds Track Artist.
        - Never fall back artist to `parentTitle` (which is the Album title!).
        """
        orig_artist = str(item.get("originalTitle") or "").strip()
        album_artist = str(item.get("grandparentTitle") or "").strip()
        track_title = str(item.get("title") or "").strip()

        is_generic_album_artist = (not album_artist) or (album_artist.lower() in self._GENERIC_ALBUM_ARTISTS)
        file_artist = ""
        if not orig_artist and is_generic_album_artist:
            file_artist = self._extract_filename_artist(item, track_title)

        if is_generic_album_artist:
            display_artist = orig_artist or file_artist or album_artist or "Unknown Artist"
        elif not orig_artist:
            display_artist = album_artist
        else:
            # Both orig_artist and album_artist are real artist names
            display_artist = orig_artist

        candidates: List[str] = []
        for cand in (orig_artist, album_artist, file_artist):
            if cand and cand.lower() not in self._GENERIC_ALBUM_ARTISTS and cand not in candidates:
                candidates.append(cand)

        return display_artist, candidates

    _BROWSER_TRANSCODE_CODECS = {
        "alac", "wma", "ape", "wv", "dsd", "dff", "dsf", "ac3", "eac3", "dts", "aiff", "aif",
    }

    _AUDIO_MIME_BY_EXT = {
        ".mp3": "audio/mpeg",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
        ".oga": "audio/ogg",
        ".opus": "audio/ogg",
        ".m4a": "audio/mp4",
        ".mp4": "audio/mp4",
        ".aac": "audio/aac",
        ".wav": "audio/wav",
        ".weba": "audio/webm",
        ".webm": "audio/webm",
    }

    def _is_part_accessible(self, part_key: Optional[str]) -> bool:
        """
        Verify via fast LAN HEAD probe that a Plex Media Part exists on disk.
        Filters out stale ghost entries left behind when folders are moved without emptying Plex Trash.
        """
        if not part_key:
            return True
        if not self.is_authenticated() or not self.server_url:
            return True

        url = part_key if part_key.startswith("http") else f"{self.server_url}{part_key}"
        headers = {**self._plex_headers(), "Accept": "*/*"}
        sess = self._get_http_session()
        try:
            resp = sess.request("HEAD", url, headers=headers, timeout=3)
            try:
                if resp.status_code == 404:
                    return False
                if resp.ok:
                    return True
                if resp.status_code == 405:
                    r2 = sess.request(
                        "GET",
                        url,
                        headers={**headers, "Range": "bytes=0-0"},
                        stream=True,
                        timeout=3,
                    )
                    try:
                        return r2.status_code != 404 and r2.ok
                    finally:
                        r2.close()
                return False
            finally:
                resp.close()
        except Exception:
            return False

    def _format_plex_track(self, idx: int, item: Dict[str, Any]) -> Dict[str, Any]:
        """Format a Plex audio track Metadata dict into our unified track schema."""
        dur_ms = int(item.get("duration") or 0)
        dur_sec = dur_ms // 1000
        mins = dur_sec // 60
        secs = dur_sec % 60

        artist_name, artist_candidates = self._resolve_plex_artists(item)
        album_name = item.get("parentTitle") or ""
        year_val = item.get("year") or item.get("parentYear")
        thumb_path = item.get("thumb") or item.get("parentThumb") or item.get("grandparentThumb") or ""
        rating_key = str(item.get("ratingKey") or "")
        audio_quality, quality_score = self._extract_audio_quality(item)

        part_key = ""
        audio_codec = ""
        for m in item.get("Media") or []:
            c = str(m.get("audioCodec") or m.get("container") or "").lower().strip()
            if c and not audio_codec:
                audio_codec = c
            for p in m.get("Part") or []:
                if p.get("key"):
                    part_key = str(p["key"])
                    audio_codec = c or audio_codec
                    break
            if part_key:
                break

        return {
            "index": idx,
            "id": rating_key,
            "playlist_item_id": item.get("playlistItemID"),
            "name": item.get("title") or "Unknown Title",
            "artist": artist_name,
            "artist_candidates": artist_candidates,
            "album": album_name,
            "year": int(year_val) if str(year_val or "").isdigit() else None,
            "album_image": self._thumb_proxy_url(thumb_path),
            "duration": dur_sec,
            "duration_formatted": f"{mins}:{secs:02d}",
            "explicit": False,
            "audio_quality": audio_quality,
            "quality_score": quality_score,
            "audio_codec": audio_codec,
            "part_key": part_key,
            "isrc": None,
            "uri": f"plex:track:{rating_key}",
            "preview_url": f"/api/plex/stream/{rating_key}" if rating_key else None,
            "platform": "plex",
        }

    # -------------------------------------------------------------------------
    # Playlist CRUD Operations
    # -------------------------------------------------------------------------

    def list_playlists(self) -> List[Dict[str, Any]]:
        """Fetch all audio playlists from the active Plex Media Server."""
        resp = self._request("GET", "/playlists", params={"playlistType": "audio"})
        items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        playlists: List[Dict[str, Any]] = []

        for p in items:
            pl_id = str(p.get("ratingKey") or "")
            if not pl_id:
                continue
            dur_sec = int(p.get("duration") or 0) // 1000
            is_smart = bool(p.get("smart", False))
            thumb_path = p.get("composite") or p.get("thumb") or ""
            mid = self.machine_id or ""
            share_url = (
                f"https://app.plex.tv/desktop/#!/server/{mid}/playlist?key=%2Fplaylists%2F{pl_id}"
                if mid else f"{self.server_url}/web/index.html#!/playlist/{pl_id}"
            )

            playlists.append({
                "id": pl_id,
                "name": p.get("title") or "Untitled Playlist",
                "description": p.get("summary") or "",
                "num_tracks": int(p.get("leafCount") or 0),
                "duration": dur_sec,
                "duration_formatted": self._format_duration_total(dur_sec),
                "image": self._thumb_proxy_url(thumb_path),
                "is_user_playlist": not is_smart,
                "smart": is_smart,
                "public": False,
                "share_url": share_url,
                "platform": "plex",
            })

        return playlists

    def get_playlist_details(self, playlist_id: str) -> Dict[str, Any]:
        """Fetch Plex audio playlist metadata and full tracklist."""
        meta_resp = self._request("GET", f"/playlists/{playlist_id}")
        meta_list = meta_resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        if not meta_list:
            raise PlexError(f"Plex playlist '{playlist_id}' not found.")
        pl = meta_list[0]

        items_resp = self._request("GET", f"/playlists/{playlist_id}/items")
        raw_tracks = items_resp.json().get("MediaContainer", {}).get("Metadata", []) or []

        tracks = [self._format_plex_track(idx, t) for idx, t in enumerate(raw_tracks)]
        total_dur_sec = sum(t["duration"] for t in tracks) or (int(pl.get("duration") or 0) // 1000)
        is_smart = bool(pl.get("smart", False))
        thumb_path = pl.get("composite") or pl.get("thumb") or ""
        mid = self.machine_id or ""
        share_url = (
            f"https://app.plex.tv/desktop/#!/server/{mid}/playlist?key=%2Fplaylists%2F{playlist_id}"
            if mid else f"{self.server_url}/web/index.html#!/playlist/{playlist_id}"
        )

        return {
            "id": str(pl.get("ratingKey") or playlist_id),
            "name": pl.get("title") or "Untitled Playlist",
            "description": pl.get("summary") or "",
            "num_tracks": len(tracks),
            "duration": total_dur_sec,
            "duration_formatted": self._format_duration_total(total_dur_sec),
            "image": self._thumb_proxy_url(thumb_path),
            "is_user_playlist": not is_smart,
            "smart": is_smart,
            "public": False,
            "share_url": share_url,
            "platform": "plex",
            "tracks": tracks,
        }

    def create_playlist(
        self,
        title: str,
        description: str = "",
        public: bool = False,
        initial_track_ids: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Create a new audio playlist on the Plex Media Server."""
        clean_title = (title or "").strip()
        if not clean_title:
            raise PlexError("Playlist title cannot be empty.")

        uri_val = self._build_metadata_uri(initial_track_ids) if initial_track_ids else ""
        params = {
            "type": "audio",
            "title": clean_title,
            "smart": "0",
            "uri": uri_val,
        }

        try:
            resp = self._request("POST", "/playlists", params=params)
        except PlexError:
            if not initial_track_ids:
                # Fallback for PMS versions requiring a server:// URI prefix even when empty
                params["uri"] = self._build_metadata_uri([])
                resp = self._request("POST", "/playlists", params=params)
            else:
                raise

        meta_list = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        if not meta_list:
            raise PlexError("Plex server did not return created playlist metadata.")

        new_pl = meta_list[0]
        new_id = str(new_pl.get("ratingKey"))

        if description and description.strip():
            try:
                self._request("PUT", f"/playlists/{new_id}", params={"summary": description.strip()})
            except Exception as e:
                logger.debug(f"Could not set initial Plex playlist summary: {e}")

        return {
            "id": new_id,
            "name": new_pl.get("title") or clean_title,
            "description": description.strip() if description else (new_pl.get("summary") or ""),
            "num_tracks": int(new_pl.get("leafCount") or 0),
            "duration": int(new_pl.get("duration") or 0) // 1000,
            "duration_formatted": "0 min",
            "image": self._thumb_proxy_url(new_pl.get("composite") or new_pl.get("thumb")),
            "is_user_playlist": True,
            "public": False,
            "share_url": f"https://app.plex.tv/desktop/#!/server/{self.machine_id or ''}/playlist?key=%2Fplaylists%2F{new_id}",
            "platform": "plex",
        }

    def rename_playlist(
        self,
        playlist_id: str,
        new_title: str,
        new_description: Optional[str] = None,
        public: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Update Plex playlist title and description (summary)."""
        clean_title = (new_title or "").strip()
        if not clean_title:
            raise PlexError("New playlist title cannot be empty.")

        params: Dict[str, str] = {"title": clean_title}
        if new_description is not None:
            params["summary"] = new_description.strip()

        self._request("PUT", f"/playlists/{playlist_id}", params=params)
        return {
            "id": str(playlist_id),
            "name": clean_title,
            "description": new_description or "",
            "public": False,
            "platform": "plex",
        }

    def set_playlist_visibility(self, playlist_id: str, public: bool) -> Dict[str, Any]:
        """Plex playlists are hosted on your private Plex Media Server."""
        if public:
            raise PlexError("Plex playlists are local to your Plex Media Server and cannot be made publicly listed on the web.")
        return {"id": str(playlist_id), "public": False, "platform": "plex"}

    def delete_playlist(self, playlist_id: str) -> bool:
        """Delete an audio playlist from the Plex Media Server."""
        self._request("DELETE", f"/playlists/{playlist_id}")
        return True

    # -------------------------------------------------------------------------
    # Track Manipulations (Add, Remove, Reorder, Shuffle, Split)
    # -------------------------------------------------------------------------

    def add_tracks(self, playlist_id: str, track_ids_or_uris: Sequence[str]) -> int:
        """Add local Plex tracks (by ratingKey or plex:track:ID) to a playlist."""
        if not track_ids_or_uris:
            return 0

        clean_ids: List[str] = []
        for raw in track_ids_or_uris:
            s = str(raw).strip()
            if s.startswith("plex:track:"):
                s = s.replace("plex:track:", "", 1)
            if s:
                clean_ids.append(s)

        if not clean_ids:
            return 0

        added = 0
        chunk_size = 100
        for i in range(0, len(clean_ids), chunk_size):
            chunk = clean_ids[i : i + chunk_size]
            uri = self._build_metadata_uri(chunk)
            self._request("PUT", f"/playlists/{playlist_id}/items", params={"uri": uri})
            added += len(chunk)

        return added

    def remove_tracks_by_indices(self, playlist_id: str, indices: Sequence[int]) -> int:
        """Remove tracks at specific 0-based indices using their unique playlistItemID."""
        if not indices:
            return 0

        details = self.get_playlist_details(playlist_id)
        if details.get("smart"):
            raise PlexError("Smart Plex playlists are rule-based and cannot have individual tracks removed manually.")

        tracks = details.get("tracks", [])
        removed = 0
        # Delete in descending index order for safety
        for idx in sorted(set(indices), reverse=True):
            if 0 <= idx < len(tracks):
                item_id = tracks[idx].get("playlist_item_id")
                if item_id is not None:
                    self._request("DELETE", f"/playlists/{playlist_id}/items/{item_id}")
                    removed += 1

        return removed

    def reorder_track(self, playlist_id: str, from_index: int, to_index: int) -> bool:
        """Reorder a single track within a Plex playlist."""
        if from_index == to_index:
            return True

        details = self.get_playlist_details(playlist_id)
        if details.get("smart"):
            raise PlexError("Smart Plex playlists cannot be manually reordered.")

        tracks = list(details.get("tracks", []))
        if not (0 <= from_index < len(tracks)) or not (0 <= to_index < len(tracks)):
            raise PlexError("Track index out of range.")

        moving = tracks.pop(from_index)
        moving_item_id = moving.get("playlist_item_id")
        if moving_item_id is None:
            raise PlexError("Track is missing Plex playlistItemID.")

        tracks.insert(to_index, moving)
        params: Dict[str, Any] = {}
        if to_index > 0:
            prev_item_id = tracks[to_index - 1].get("playlist_item_id")
            if prev_item_id is not None:
                params["after"] = prev_item_id

        self._request("PUT", f"/playlists/{playlist_id}/items/{moving_item_id}/move", params=params)
        return True

    def reorder_tracks(self, playlist_id: str, from_index: int, to_index: int) -> bool:
        """Alias matching SpotifyClient signature."""
        return self.reorder_track(playlist_id, from_index, to_index)

    def clear_playlist(self, playlist_id: str) -> None:
        """Remove all items from a standard Plex audio playlist."""
        self._request("DELETE", f"/playlists/{playlist_id}/items")

    def shuffle_playlist(self, playlist_id: str) -> Dict[str, Any]:
        """Randomly shuffle tracks in a Plex playlist."""
        details = self.get_playlist_details(playlist_id)
        if details.get("smart"):
            raise PlexError("Smart Plex playlists cannot be shuffled permanently.")
        tracks = details.get("tracks", [])
        if len(tracks) <= 1:
            return {"success": True, "shuffled_count": len(tracks), "message": "Playlist has fewer than 2 tracks."}

        ids = [t["id"] for t in tracks]
        random.shuffle(ids)
        self.clear_playlist(playlist_id)
        self.add_tracks(playlist_id, ids)
        return {
            "success": True,
            "shuffled_count": len(ids),
            "message": f"Shuffled {len(ids)} tracks in Plex playlist '{details['name']}'!",
        }

    def reorder_playlist_sorted(
        self,
        playlist_id: str,
        sort_by: str = "title",
        ascending: bool = True,
    ) -> Dict[str, Any]:
        """Permanently sort a Plex playlist by title, artist, album, or duration."""
        details = self.get_playlist_details(playlist_id)
        if details.get("smart"):
            raise PlexError("Smart Plex playlists cannot be manually sorted.")
        tracks = list(details.get("tracks", []))
        if len(tracks) <= 1:
            return {"success": True, "sorted_count": len(tracks)}

        key_map = {
            "title": lambda t: (t.get("name") or "").lower(),
            "artist": lambda t: (t.get("artist") or "").lower(),
            "album": lambda t: (t.get("album") or "").lower(),
            "duration": lambda t: int(t.get("duration") or 0),
        }
        key_fn = key_map.get(sort_by, key_map["title"])
        tracks.sort(key=key_fn, reverse=not ascending)

        sorted_ids = [t["id"] for t in tracks]
        self.clear_playlist(playlist_id)
        self.add_tracks(playlist_id, sorted_ids)
        return {"success": True, "sorted_count": len(sorted_ids)}

    def split_playlist(
        self,
        playlist_id: str,
        max_tracks: int = 99,
        rename_original: bool = True,
    ) -> Dict[str, Any]:
        """Split a large Plex playlist (> max_tracks) into numbered chunks."""
        details = self.get_playlist_details(playlist_id)
        if details.get("smart"):
            raise PlexError("Smart Plex playlists cannot be split directly.")

        tracks = details.get("tracks", [])
        total = len(tracks)
        orig_name = details.get("name") or "Playlist"
        orig_desc = details.get("description") or ""

        if total <= max_tracks:
            return {
                "success": True,
                "needed_split": False,
                "total_tracks": total,
                "total_playlists": 1,
                "playlists": [details],
                "message": f"Playlist '{orig_name}' has {total} tracks (<= {max_tracks}); no split needed.",
            }

        match = re.match(r"^(.*?)(?:\s*[-_]?\s*(\d+))?$", orig_name)
        base_name = match.group(1).strip() if (match and match.group(2)) else orig_name.strip()
        num_parts = math.ceil(total / max_tracks)

        result_playlists: List[Dict[str, Any]] = []

        # Create parts 2..N first
        for part_idx in range(1, num_parts):
            chunk = tracks[part_idx * max_tracks : (part_idx + 1) * max_tracks]
            chunk_ids = [t["id"] for t in chunk]
            part_title = f"{base_name} {part_idx + 1}"
            new_pl = self.create_playlist(
                title=part_title,
                description=orig_desc,
                initial_track_ids=chunk_ids,
            )
            result_playlists.append(new_pl)

        # Trim original playlist down to first max_tracks
        indices_to_remove = list(range(max_tracks, total))
        self.remove_tracks_by_indices(playlist_id, indices_to_remove)
        if rename_original:
            self.rename_playlist(playlist_id, f"{base_name} 1", orig_desc)

        updated_orig = self.get_playlist_details(playlist_id)
        result_playlists.insert(0, updated_orig)

        return {
            "success": True,
            "needed_split": True,
            "base_name": base_name,
            "total_tracks": total,
            "total_playlists": num_parts,
            "playlists": result_playlists,
            "message": f"Split '{orig_name}' ({total} tracks) into {num_parts} Plex playlists!",
        }

    # -------------------------------------------------------------------------
    # Duplicates Finder & Cleaner
    # -------------------------------------------------------------------------

    def _fold_accents(self, s: str) -> str:
        """Fold accents/diacritics (e.g. Bublé -> Buble, Céline -> Celine, ß -> ss) and Unicode dashes."""
        if not s:
            return ""
        s = s.replace("ß", "ss").replace("ẞ", "SS")
        s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015]", "-", s)
        nfkd = unicodedata.normalize("NFKD", s)
        return "".join(ch for ch in nfkd if not unicodedata.combining(ch))

    def _clean_base_title(self, title: str) -> str:
        """Strip edition/remaster/radio-edition/featuring suffixes to isolate the core song title."""
        if not title:
            return ""
        t = title.strip()
        # 1. Strip bracketed tags like (Radio Edition), [2011 Remaster], (feat. ...), (Single Edit), etc.
        edition_kw = (
            r"feat\.?|ft\.?|featuring|remaster(?:ed)?|version|edition|edit|explicit|clean|deluxe|"
            r"radio|single|album|original|extended|club|mix|remix|live|acoustic|unplugged|"
            r"instrumental|karaoke|mono|stereo|bonus|anniversary|re-?recorded|vip|dub"
        )
        t = re.sub(
            rf"\s*[\(\[\{{][^()\[\]\{{}}]*\b(?:{edition_kw})\b[^()\[\]\{{}}]*[\)\]\}}]",
            "",
            t,
            flags=re.I,
        ).strip()
        # 2. Strip trailing dash suffixes like " - Radio Edition", " - 2011 Remastered", " - Single Edit"
        t = re.sub(
            rf"\s+[-–—]\s+.*?\b(?:{edition_kw})\b.*$",
            "",
            t,
            flags=re.I,
        ).strip()
        # 3. Strip unbracketed " feat. Artist" / " ft. Artist" at end of title
        t = re.sub(r"\s+\b(?:feat\.?|ft\.?|featuring)\b\s+.*$", "", t, flags=re.I).strip()
        return t or title.strip()

    def _detect_special_variants(self, raw_title: str) -> Set[str]:
        """Detect explicit non-standard song variants (live, acoustic, instrumental, karaoke, remix, festive)."""
        low = self._fold_accents(raw_title or "").lower()
        variants: Set[str] = set()
        checks = {
            "live": r"\blive\b",
            "instrumental": r"\binstrumental\b",
            "karaoke": r"\bkaraoke\b",
            "acoustic": r"\b(?:acoustic|unplugged)\b",
            "remix": r"\b(?:remix|club mix|dub mix|vip mix|sped up|slowed)\b",
            "alt": r"\b(?:extra festive|demo|commentary|a\s*cappella|acapella)\b",
        }
        for name, pat in checks.items():
            if re.search(pat, low):
                variants.add(name)
        return variants

    def _normalize_string(self, s: str) -> str:
        if not s:
            return ""
        s = self._fold_accents(s).lower()
        s = s.replace("&", " and ").replace("+", " and ")
        s = re.sub(r"['’‘`´]", "", s)
        s = self._clean_base_title(s)
        s = re.sub(r"\s*[\(\[\{].*?[\)\]\}]", "", s)
        s = re.sub(r"[^\w\s]", " ", s)
        return " ".join(s.split())

    def find_duplicates(self, playlist_id: str) -> Dict[str, Any]:
        """Find duplicate tracks within a Plex playlist."""
        details = self.get_playlist_details(playlist_id)
        tracks = details.get("tracks", [])

        seen_ids: Dict[str, int] = {}
        seen_normalized: Dict[str, int] = {}
        duplicate_indices: Set[int] = set()
        groups: Dict[str, List[Dict[str, Any]]] = {}

        for t in tracks:
            idx = t["index"]
            tid = t.get("id") or ""
            norm_key = f"{self._normalize_string(t.get('name') or '')} - {self._normalize_string(t.get('artist') or '')}"

            is_dup = False
            group_key = norm_key or tid

            if tid and tid in seen_ids:
                is_dup = True
                duplicate_indices.add(idx)
            elif tid:
                seen_ids[tid] = idx

            if norm_key and norm_key != " - " and norm_key in seen_normalized:
                is_dup = True
                duplicate_indices.add(idx)
            elif norm_key and norm_key != " - ":
                seen_normalized[norm_key] = idx

            if is_dup:
                if group_key not in groups:
                    first_idx = seen_normalized.get(group_key, seen_ids.get(tid))
                    first_track = next((x for x in tracks if x["index"] == first_idx), None)
                    if first_track:
                        first_copy = dict(first_track)
                        first_copy["is_duplicate"] = False
                        groups[group_key] = [first_copy]
                    else:
                        groups[group_key] = []
                dup_copy = dict(t)
                dup_copy["is_duplicate"] = True
                groups[group_key].append(dup_copy)

        formatted_groups = [{"key": k, "tracks": v, "count": len(v)} for k, v in groups.items()]
        return {
            "playlist_id": playlist_id,
            "playlist_name": details.get("name"),
            "total_tracks": len(tracks),
            "duplicate_count": len(duplicate_indices),
            "duplicate_indices": sorted(duplicate_indices),
            "groups": formatted_groups,
        }

    def clean_duplicates(
        self,
        playlist_id: str,
        indices: Optional[Sequence[int]] = None,
    ) -> Dict[str, Any]:
        """Remove duplicate tracks from a Plex playlist."""
        if indices is not None:
            target_indices = sorted({int(i) for i in indices if int(i) >= 0})
        else:
            dup_info = self.find_duplicates(playlist_id)
            target_indices = dup_info.get("duplicate_indices", [])

        if not target_indices:
            return {"success": True, "removed_count": 0, "message": "No duplicates selected to remove."}

        removed = self.remove_tracks_by_indices(playlist_id, target_indices)
        return {
            "success": True,
            "removed_count": removed,
            "message": f"Removed {removed} duplicate track(s) from Plex playlist.",
        }

    # -------------------------------------------------------------------------
    # Local Plex Library Search & Track Matching
    # -------------------------------------------------------------------------

    def search_catalog(self, query: str, limit: int = 50, title_only: bool = False) -> List[Dict[str, Any]]:
        """Search audio tracks (type=10) in the user's Plex Media Server music library without 5-item hub caps."""
        clean_q = (query or "").strip()
        if not clean_q:
            return []

        tracks_raw: List[Dict[str, Any]] = []
        seen_keys: Set[str] = set()
        direct_ok = False

        def _collect(items: Sequence[Dict[str, Any]]) -> None:
            for item in items:
                if item.get("type") and item.get("type") != "track":
                    continue
                rk = str(item.get("ratingKey") or "")
                if rk and rk not in seen_keys:
                    seen_keys.add(rk)
                    tracks_raw.append(item)

        # 1. Fast direct track title query (returns ALL matching tracks up to `limit`, avoiding /hubs/search 5-track cap)
        try:
            if self.music_section_id:
                ep = f"/library/sections/{self.music_section_id}/all"
            else:
                ep = "/library/all"
            resp = self._request(
                "GET",
                ep,
                params={
                    "type": 10,
                    "title": clean_q,
                    "excludeElements": "Genre,Country,Director,Writer,Producer,Role,Similar",
                    "X-Plex-Container-Start": 0,
                    "X-Plex-Container-Size": limit,
                },
            )
            direct_ok = True
            _collect(resp.json().get("MediaContainer", {}).get("Metadata", []) or [])
        except Exception as e:
            logger.debug(f"Plex direct library track search error: {e}")

        # 2. Supplement with /search?type=10 whenever direct title prefix query returned 0 hits
        #    (e.g. curly apostrophe at start of title like "It’s..." vs "It's..."), or for interactive search.
        if not tracks_raw or (not title_only and len(tracks_raw) < 3) or not direct_ok:
            try:
                s_params: Dict[str, Any] = {
                    "type": 10,
                    "query": clean_q,
                    "X-Plex-Container-Start": 0,
                    "X-Plex-Container-Size": limit,
                }
                if self.music_section_id:
                    s_params["sectionId"] = self.music_section_id
                s_resp = self._request("GET", "/search", params=s_params)
                _collect(s_resp.json().get("MediaContainer", {}).get("Metadata", []) or [])
            except Exception as e:
                logger.debug(f"Plex /search fallback error: {e}")

        # 3. Legacy /hubs/search fallback if server didn't support /library/all or /search
        if not tracks_raw and not direct_ok:
            try:
                h_params: Dict[str, Any] = {"query": clean_q, "limit": limit}
                if self.music_section_id:
                    h_params["sectionId"] = self.music_section_id
                h_resp = self._request("GET", "/hubs/search", params=h_params)
                for hub in h_resp.json().get("MediaContainer", {}).get("Hub", []) or []:
                    if hub.get("type") == "track":
                        _collect(hub.get("Metadata", []) or [])
            except Exception as e:
                logger.debug(f"Plex /hubs/search fallback error: {e}")

        return [self._format_plex_track(i, t) for i, t in enumerate(tracks_raw[:limit])]

    def _strip_leading_the(self, norm_artist: str) -> str:
        if norm_artist.startswith("the ") and len(norm_artist) > 4:
            return norm_artist[4:].strip()
        return norm_artist

    def search_track(
        self,
        isrc: Optional[str] = None,
        title: Optional[str] = None,
        artist: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Match a track against the user's local Plex music library.
        Handles curly vs. straight apostrophes, >20 cover versions of classic songs,
        Various Artists compilations, and strict artist verification.
        """
        if not title:
            return None

        clean_title = self._clean_base_title(title)

        all_artist_parts: List[str] = []
        if artist:
            all_artist_parts = [
                p.strip()
                for p in re.split(r"[,&/]|feat\.|ft\.|featuring|with\s+", artist, flags=re.I)
                if p.strip()
            ]

        norm_target_title = self._normalize_string(clean_title)
        norm_target_artists = [
            self._strip_leading_the(self._normalize_string(a))
            for a in all_artist_parts
            if self._normalize_string(a)
        ]
        target_variants = self._detect_special_variants(title)
        if not norm_target_title:
            return None

        # Build Plex SQLite-friendly title queries:
        # 1. Exact cleaned base title (without "(Radio Edition)", "- Remastered", etc.)
        # 2. Accent-folded version if title contains accents (e.g. "Feliz Navidad" / "Pokémon")
        # 3. Longest punctuation/apostrophe-free phrase (handles ASCII "'" vs MusicBrainz curly "’" in Plex SQLite!)
        queries: List[str] = [clean_title]
        if "'" in clean_title:
            queries.append(clean_title.replace("'", "’"))
        if "’" in clean_title:
            queries.append(clean_title.replace("’", "'"))
        folded_title = self._fold_accents(clean_title)
        if folded_title.lower() != clean_title.lower() and folded_title not in queries:
            queries.append(folded_title)

        fragments = [
            frag.strip()
            for frag in re.split(r"['’‘`´&/\-:;!?.,()\[\]]+", clean_title)
            if len(frag.strip()) >= 4
        ]
        if fragments:
            longest_frag = max(fragments, key=len)
            if longest_frag.lower() != clean_title.lower() and longest_frag not in queries:
                queries.append(longest_frag)

        best_hit: Optional[Dict[str, Any]] = None
        best_rank: Tuple[int, int, int, int] = (-1, -1, -1, -1)
        ranked_candidates: List[Tuple[Tuple[int, int, int, int], Dict[str, Any]]] = []
        part_access_cache: Dict[str, bool] = {}

        def _pick_best_accessible() -> Tuple[Optional[Dict[str, Any]], Tuple[int, int, int, int]]:
            ranked_candidates.sort(key=lambda pair: pair[0], reverse=True)
            for cand_rank, cand_hit in ranked_candidates:
                pk = str(cand_hit.get("part_key") or "")
                if pk:
                    if pk not in part_access_cache:
                        part_access_cache[pk] = self._is_part_accessible(pk)
                    if not part_access_cache[pk]:
                        continue
                winner = dict(cand_hit)
                winner["match_type"] = "title_artist"
                return winner, cand_rank
            return None, (-1, -1, -1, -1)

        # Evaluate ALL relevant candidate hits across queries so we never stop before finding a live FLAC / high-bitrate file!
        seen_hit_ids: Set[str] = set()
        for q_idx, q in enumerate(queries):
            # Only skip fallback queries if we already verified an accessible exact lossless match on disk
            if q_idx > 0 and best_hit is not None and best_rank[0] >= 4 and best_rank[3] >= 5000:
                break
            hits = self.search_catalog(q, limit=60, title_only=True)
            added_in_pass = False
            for hit in hits:
                hid = str(hit.get("id") or "")
                if hid in seen_hit_ids:
                    continue
                seen_hit_ids.add(hid)

                raw_hit_name = hit.get("name") or ""
                h_title = self._normalize_string(raw_hit_name)
                if not h_title:
                    continue

                # Gather ALL normalized artist fields for this Plex item (originalTitle, grandparentTitle/AlbumArtist, filename)
                raw_cand_artists = list(hit.get("artist_candidates") or [])
                if hit.get("artist") and hit["artist"] not in raw_cand_artists:
                    raw_cand_artists.append(hit["artist"])

                norm_hit_artists: List[Tuple[str, str]] = []
                for ca in raw_cand_artists:
                    nca = self._normalize_string(ca)
                    if nca and nca not in self._GENERIC_ALBUM_ARTISTS:
                        norm_hit_artists.append((nca, self._strip_leading_the(nca)))

                # 1. Base Title Similarity (2..4)
                if h_title == norm_target_title:
                    title_score = 4
                elif len(norm_target_title) >= 4 and (
                    f" {norm_target_title} " in f" {h_title} "
                    or f" {h_title} " in f" {norm_target_title} "
                ):
                    title_score = 3
                elif len(norm_target_title) >= 6 and (norm_target_title in h_title or h_title in norm_target_title):
                    title_score = 2
                else:
                    continue

                # 2. Artist Similarity across Artist, Album Artist, and Filename (1..4; 0 = rejected!)
                artist_score = 0
                if norm_target_artists:
                    for ta in norm_target_artists:
                        if not ta:
                            continue
                        for h_raw, h_stripped in norm_hit_artists:
                            if ta == h_stripped or ta == h_raw:
                                artist_score = max(artist_score, 4)
                            elif len(ta) >= 3 and (ta in h_stripped or (len(h_stripped) >= 3 and h_stripped in ta)):
                                artist_score = max(artist_score, 3)
                        if artist_score < 2 and len(ta) >= 4 and ta in h_title:
                            artist_score = max(artist_score, 2)
                    if artist_score == 0:
                        continue
                else:
                    artist_score = 1

                # 3. Edition / Variant Fidelity (0..3)
                #    Prefer standard/remaster/radio-edit over Live/Karaoke/Instrumental/Extra-Festive
                #    UNLESS the source track itself asked for Live/Instrumental/etc.!
                hit_variants = self._detect_special_variants(raw_hit_name)
                if hit_variants == target_variants:
                    edition_score = 3
                elif target_variants and target_variants.issubset(hit_variants):
                    edition_score = 2
                elif not target_variants and hit_variants:
                    # Candidate is Live/Karaoke/Extra-Festive while user wanted standard studio version
                    edition_score = 1
                else:
                    edition_score = 1

                # 4. Audio Quality Score (FLAC/ALAC/WAV ~6000+ > AAC 320k 355 > MP3 320k 320 > OGG 192k 227 > MP3 192k 192 > MP3 128k 128)
                quality_score = int(hit.get("quality_score") or 0)

                rank = (title_score, artist_score, edition_score, quality_score)
                ranked_candidates.append((rank, hit))
                added_in_pass = True

            if added_in_pass:
                best_hit, best_rank = _pick_best_accessible()

        return best_hit

    def search_tracks_batch(
        self,
        tracks: Sequence[Dict[str, Any]],
        max_workers: int = 8,
    ) -> List[Optional[Dict[str, Any]]]:
        """Match multiple tracks in parallel against the Plex Media Server (~8x faster on large playlists)."""
        if not tracks:
            return []
        if len(tracks) == 1:
            t0 = tracks[0]
            return [self.search_track(isrc=t0.get("isrc"), title=t0.get("name") or t0.get("title"), artist=t0.get("artist"))]

        def _match_one(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            return self.search_track(
                isrc=item.get("isrc"),
                title=item.get("name") or item.get("title"),
                artist=item.get("artist"),
            )

        workers = min(max_workers, len(tracks))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(_match_one, tracks))

    # -------------------------------------------------------------------------
    # Thumbnail & Audio Stream Proxy Helpers
    # -------------------------------------------------------------------------

    def fetch_thumb_bytes(self, thumb_path: str) -> Tuple[bytes, str]:
        """Fetch cover artwork bytes from Plex server so X-Plex-Token stays strictly server-side."""
        if not thumb_path or not thumb_path.startswith("/") or thumb_path.startswith("//") or ".." in thumb_path:
            raise PlexError("Invalid Plex thumbnail path.")
        resp = self._request("GET", thumb_path, headers={"Accept": "image/*,*/*;q=0.8"})
        content_type = resp.headers.get("Content-Type", "image/jpeg")
        return resp.content, content_type

    def get_track_preview(self, track_id: str) -> Dict[str, Any]:
        """Return track metadata and local audio proxy URL for the Web UI preview player."""
        resp = self._request("GET", f"/library/metadata/{track_id}")
        items = resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        if not items:
            raise PlexError(f"Plex track '{track_id}' not found.")
        formatted = self._format_plex_track(0, items[0])
        mid = self.machine_id or ""
        web_url = (
            f"https://app.plex.tv/desktop/#!/server/{mid}/details?key=%2Flibrary%2Fmetadata%2F{track_id}"
            if mid else f"{self.server_url}/web/index.html"
        )
        return {
            "id": formatted["id"],
            "name": formatted["name"],
            "artist": formatted["artist"],
            "album": formatted["album"],
            "album_image": formatted["album_image"],
            "duration": formatted["duration"],
            "duration_formatted": formatted["duration_formatted"],
            "preview_url": f"/api/plex/stream/{track_id}",
            "web_url": web_url,
        }

    def open_track_stream(
        self,
        track_id: str,
        range_header: Optional[str] = None,
        _allow_fallback: bool = True,
    ) -> requests.Response:
        """
        Open a streaming response to the underlying audio file on the Plex Media Server.
        - Overrides Accept: */* for binary audio streaming and forwards HTTP Range headers.
        - Transparently transcodes non-browser codecs (ALAC, WMA, APE, DSD, AIFF) to 320k MP3 via Plex.
        - Auto-recovers stale/moved ghost entries (404 on disk) by resolving a live sibling copy in the library.
        """
        meta_resp = self._request("GET", f"/library/metadata/{track_id}")
        items = meta_resp.json().get("MediaContainer", {}).get("Metadata", []) or []
        if not items:
            raise PlexError(f"Plex track '{track_id}' not found.")

        item = items[0]
        candidate_parts: List[Tuple[int, int, str, str]] = []
        for m_idx, media in enumerate(item.get("Media") or []):
            codec = str(media.get("audioCodec") or media.get("container") or "").lower().strip()
            for p_idx, part in enumerate(media.get("Part") or []):
                pk = part.get("key")
                if pk:
                    candidate_parts.append((m_idx, p_idx, str(pk), codec))

        stream_headers: Dict[str, str] = {"Accept": "*/*"}
        if range_header:
            stream_headers["Range"] = range_header

        for m_idx, p_idx, part_key, codec in candidate_parts:
            if codec in self._BROWSER_TRANSCODE_CODECS:
                if not self._is_part_accessible(part_key):
                    continue
                transcode_params = {
                    "path": f"/library/metadata/{track_id}",
                    "mediaIndex": str(m_idx),
                    "partIndex": str(p_idx),
                    "protocol": "http",
                    "directPlay": "0",
                    "directStream": "0",
                    "audioBoost": "100",
                    "maxAudioBitrate": "320",
                }
                try:
                    return self._request(
                        "GET",
                        "/music/:/transcode/universal/start.mp3",
                        params=transcode_params,
                        headers={"Accept": "*/*"},
                        stream=True,
                        timeout=30,
                    )
                except PlexError as e:
                    logger.debug(f"Plex universal transcode fallback notice for {track_id}: {e}")

            try:
                resp = self._request("GET", part_key, headers=stream_headers, stream=True, timeout=30)
                ext = os.path.splitext(part_key.split("?")[0])[1].lower()
                ct = (resp.headers.get("Content-Type") or "").lower()
                if (not ct or "octet-stream" in ct) and ext in self._AUDIO_MIME_BY_EXT:
                    resp.headers["Content-Type"] = self._AUDIO_MIME_BY_EXT[ext]
                return resp
            except PlexError as e:
                if "404" in str(e):
                    continue
                raise

        # Auto-recover when playlist points to a stale ghost entry whose folder was moved on disk
        if _allow_fallback:
            formatted = self._format_plex_track(0, item)
            artist_tries: List[Optional[str]] = []
            primary_art = formatted.get("artist") or ""
            if primary_art and primary_art != "Unknown Artist":
                artist_tries.append(primary_art)
            for ca in formatted.get("artist_candidates") or []:
                if ca and ca not in artist_tries:
                    artist_tries.append(ca)
            if not artist_tries:
                artist_tries.append(None)

            for art in artist_tries:
                live_hit = self.search_track(title=formatted.get("name"), artist=art)
                if live_hit and str(live_hit.get("id")) != str(track_id):
                    logger.info(
                        f"Plex track {track_id} ('{formatted.get('name')}') returned 404 on disk; "
                        f"auto-streaming live sibling {live_hit['id']} ({live_hit.get('audio_quality')})."
                    )
                    return self.open_track_stream(
                        str(live_hit["id"]),
                        range_header=range_header,
                        _allow_fallback=False,
                    )

        title_disp = item.get("title") or track_id
        raise PlexError(
            f"Audio file for '{title_disp}' is unavailable on the Plex server (404 — file moved or deleted; empty Plex Library Trash to clean up stale entries)."
        )
