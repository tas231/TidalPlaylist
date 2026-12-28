"""FastAPI server providing REST API and static frontend for Tidal Playlist Manager."""

import csv
import io
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from tidal_manager.client import TidalAuthError, TidalClient, TidalManagerError
from tidal_manager.config import BASE_DIR
from tidal_manager.local_matcher import (
    match_playlist_against_local,
    pick_directory_dialog,
    scan_local_directory,
)
from tidal_manager.plex_client import PlexAuthError, PlexClient, PlexError
from tidal_manager.spotify_client import SpotifyAuthError, SpotifyClient, SpotifyError

app = FastAPI(
    title="TIDAL, Spotify & Plex Playlist Manager API",
    version="1.7.4",
    description="REST API for managing TIDAL, Spotify, and Plex playlists, moving/copying tracks within and across platforms, splitting, merging, duplicates cleaning, and catalog search.",
)

# Allow CORS for development if needed
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global client singletons
client = TidalClient()
spotify_client = SpotifyClient()
plex_client = PlexClient()

# -----------------------------------------------------------------------------
# Pydantic Request / Response Models
# -----------------------------------------------------------------------------

class CreatePlaylistRequest(BaseModel):
    name: str = Field(..., min_length=1, description="Playlist title")
    description: Optional[str] = Field("", description="Optional playlist description")
    public: Optional[bool] = Field(False, description="Whether playlist should be public")


class RenamePlaylistRequest(BaseModel):
    name: str = Field(..., min_length=1, description="New playlist title")
    description: Optional[str] = Field(None, description="Optional updated description")
    public: Optional[bool] = Field(None, description="Optional updated public/private visibility")


class PlaylistVisibilityRequest(BaseModel):
    public: bool = Field(..., description="True to make playlist public, False for private")


class TrackOperationRequest(BaseModel):
    from_id: str = Field(..., description="Source playlist ID")
    to_id: str = Field(..., description="Destination playlist ID")
    indices: Optional[List[int]] = Field(None, description="List of track indices to copy/move")
    track_ids: Optional[List[str]] = Field(None, description="List of track IDs to copy/move")
    allow_duplicates: Optional[bool] = Field(True, description="Whether to allow duplicate tracks")


class RemoveTracksRequest(BaseModel):
    indices: Optional[List[int]] = Field(None, description="Track indices to remove")
    track_ids: Optional[List[str]] = Field(None, description="Track IDs to remove")


class SplitPlaylistRequest(BaseModel):
    max_tracks: Optional[int] = Field(99, ge=1, le=1000, description="Max tracks per playlist chunk")
    rename_original: Optional[bool] = Field(True, description="Whether to rename original playlist to '[Name] 1'")


class MergePlaylistsRequest(BaseModel):
    source_ids: List[str] = Field(..., min_items=1, description="List of source playlist IDs to merge")
    target_title: str = Field(..., min_length=1, description="Title of merged playlist")
    target_description: Optional[str] = Field("", description="Description of merged playlist")
    deduplicate: Optional[bool] = Field(True, description="Remove duplicate tracks during merge")


class SortPlaylistRequest(BaseModel):
    sort_by: str = Field("title", description="Sort by 'title', 'artist', 'album', or 'duration'")
    ascending: Optional[bool] = Field(True, description="Sort ascending (A-Z) or descending (Z-A)")


class ReorderTrackRequest(BaseModel):
    from_index: int = Field(..., ge=0, description="Current track index (0-based)")
    to_index: int = Field(..., ge=0, description="Target track index (0-based)")


class ImportPlaylistRequest(BaseModel):
    title: Optional[str] = Field(None, description="Playlist title override")
    content: str = Field(..., description="Raw text of JSON, CSV, or M3U file")
    format_type: Optional[str] = Field("auto", description="'auto', 'json', 'csv', or 'm3u'")
    description: Optional[str] = Field("Imported via TIDAL Playlist Manager", description="Playlist description")
    target_playlist_id: Optional[str] = Field(None, description="Target playlist ID to append tracks to")
    platform: Optional[str] = Field("tidal", description="Target platform: 'tidal', 'spotify', or 'plex'")


class SpotifyConfigRequest(BaseModel):
    client_id: str = Field(..., min_length=5, description="Spotify App Client ID")
    client_secret: str = Field(..., min_length=5, description="Spotify App Client Secret")
    redirect_uri: Optional[str] = Field(None, description="Optional custom OAuth redirect URI")


class PlexManualConnectRequest(BaseModel):
    server_url: str = Field(..., min_length=3, description="Plex Media Server URL (e.g. http://192.168.1.50:32400)")
    token: str = Field(..., min_length=4, description="X-Plex-Token")


class PlexSelectServerRequest(BaseModel):
    machine_id: str = Field(..., min_length=1, description="Discovered Plex server machineIdentifier")


class PlexMusicSectionRequest(BaseModel):
    section_id: Optional[str] = Field(None, description="Plex music library section ID (empty/None for all)")


class MatchLocalDirectoryRequest(BaseModel):
    directory_path: str = Field(..., min_length=1, description="Local folder path to recursively scan")
    max_files: Optional[int] = Field(50000, ge=1, le=200000, description="Max audio files to scan")


class BrowseFolderRequest(BaseModel):
    initial_dir: Optional[str] = Field(None, description="Initial directory path to focus dialog on")


class RemoveLocalTracksRequest(BaseModel):
    indices: List[int] = Field(..., min_items=1, description="Track indices to remove from playlist")


class CleanDuplicatesRequest(BaseModel):
    indices: Optional[List[int]] = Field(None, description="Specific track indices to remove as duplicates")



class AddMatchedTrackRequest(BaseModel):
    track_id: Optional[str] = Field(None, description="Direct track ID if already on same platform")
    title: str = Field(..., min_length=1, description="Track title")
    artist: Optional[str] = Field("", description="Track artist")
    isrc: Optional[str] = Field(None, description="Optional 12-char ISRC")


class UniversalTransferRequest(BaseModel):
    from_platform: str = Field(..., description="'tidal', 'spotify', or 'plex'")
    to_platform: str = Field(..., description="'tidal', 'spotify', or 'plex'")
    from_playlist_id: str = Field(..., description="Source playlist ID")
    to_playlist_id: str = Field(..., description="Destination playlist ID")
    indices: List[int] = Field(..., min_items=1, description="Track indices in source playlist")
    is_move: Optional[bool] = Field(False, description="Whether to remove tracks from source after copy")


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

def ensure_authenticated():
    if not client.is_logged_in():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated with Tidal. Please log in first.",
        )


def get_platform_client(platform: str):
    """Retrieve the client instance for specified platform with auth check."""
    p = (platform or "").lower().strip()
    if p == "tidal":
        if not client.is_logged_in():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not logged in to TIDAL.")
        return client
    elif p == "spotify":
        if not spotify_client.is_authenticated():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not logged in to Spotify.")
        return spotify_client
    elif p == "plex":
        if not plex_client.is_authenticated():
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not connected to a Plex Media Server.")
        return plex_client
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported platform '{platform}'. Choose 'tidal', 'spotify', or 'plex'.",
        )



# -----------------------------------------------------------------------------
# Authentication Routes
# -----------------------------------------------------------------------------

@app.get("/api/auth/status")
def get_auth_status():
    """Get the current authentication status and user details."""
    logged_in = client.is_logged_in()
    user_info = client.get_user_info() if logged_in else {"logged_in": False}
    return {
        "logged_in": logged_in,
        "user": user_info,
    }


@app.post("/api/auth/start")
def start_auth():
    """Start the OAuth2 Device Authorization login flow."""
    try:
        return client.start_oauth_login()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to start device login: {e}")


@app.get("/api/auth/poll")
def poll_auth():
    """Poll the status of the OAuth2 device authorization."""
    try:
        return client.poll_oauth_login()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/auth/logout")
def logout():
    """Log out and remove local credentials."""
    client.logout()
    return {"success": True, "message": "Logged out successfully"}


# -----------------------------------------------------------------------------
# Spotify Authentication Routes
# -----------------------------------------------------------------------------

@app.get("/api/spotify/status")
def get_spotify_status():
    """Get the current Spotify configuration and authentication status."""
    configured = spotify_client.is_configured()
    authenticated = spotify_client.is_authenticated()
    user_info = None
    error_detail = None

    if authenticated:
        try:
            user_info = spotify_client.get_current_user()
        except Exception as e:
            err_msg = str(e)
            logger.warning(f"Failed to fetch Spotify user: {err_msg}")
            authenticated = False
            if "Active premium subscription required" in err_msg or "403" in err_msg:
                error_detail = "Active Spotify Premium subscription required for the owner of the Spotify Developer App (Spotify API policy)."
            else:
                error_detail = err_msg

    return {
        "configured": configured,
        "authenticated": authenticated,
        "client_id": spotify_client.client_id,
        "redirect_uri": spotify_client.redirect_uri,
        "user": user_info,
        "error": error_detail,
    }


@app.post("/api/spotify/config")
def set_spotify_config(payload: SpotifyConfigRequest):
    """Save Spotify Client ID and Client Secret."""
    try:
        spotify_client.set_config(
            client_id=payload.client_id,
            client_secret=payload.client_secret,
            redirect_uri=payload.redirect_uri,
        )
        return {"success": True, "configured": True}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/spotify/auth-url")
def get_spotify_auth_url():
    """Generate the Spotify OAuth authorization URL."""
    try:
        url = spotify_client.get_auth_url()
        return {"auth_url": url}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/spotify/callback")
def spotify_callback(code: Optional[str] = None, error: Optional[str] = None):
    """Handle the OAuth2 callback from Spotify."""
    if error:
        html = f"""
        <html>
        <head><title>Spotify Connection Error</title></head>
        <body style="background:#121212;color:#fff;font-family:sans-serif;padding:40px;text-align:center;">
          <h2 style="color:#ff4444;">Spotify Connection Denied</h2>
          <p>{error}</p>
          <button onclick="window.close()" style="background:#333;color:#fff;padding:10px 20px;border:none;border-radius:4px;cursor:pointer;">Close Window</button>
        </body>
        </html>
        """
        return Response(content=html, media_type="text/html")

    if not code:
        raise HTTPException(status_code=400, detail="Authorization code is missing.")

    try:
        spotify_client.exchange_code(code)
        html = """
        <html>
        <head><title>Spotify Connected</title></head>
        <body style="background:#121212;color:#fff;font-family:sans-serif;padding:40px;text-align:center;">
          <h2 style="color:#1DB954;">Spotify Connected Successfully!</h2>
          <p>You can close this window now.</p>
          <script>
            try {
              if (window.opener) {
                window.opener.postMessage({ type: 'SPOTIFY_AUTH_SUCCESS' }, '*');
                window.close();
              } else {
                setTimeout(function() { window.location.href = '/?spotify_connected=1'; }, 1500);
              }
            } catch (e) {
              window.location.href = '/?spotify_connected=1';
            }
          </script>
        </body>
        </html>
        """
        return Response(content=html, media_type="text/html")
    except Exception as e:
        html = f"""
        <html>
        <head><title>Spotify Connection Error</title></head>
        <body style="background:#121212;color:#fff;font-family:sans-serif;padding:40px;text-align:center;">
          <h2 style="color:#ff4444;">Spotify Authentication Failed</h2>
          <p>{e}</p>
          <button onclick="window.close()" style="background:#333;color:#fff;padding:10px 20px;border:none;border-radius:4px;cursor:pointer;">Close Window</button>
        </body>
        </html>
        """
        return Response(content=html, media_type="text/html")


@app.post("/api/spotify/logout")
def spotify_logout():
    """Disconnect Spotify account."""
    spotify_client.logout()
    return {"success": True, "message": "Spotify account disconnected."}


# -----------------------------------------------------------------------------
# Plex Media Server Authentication & Proxy Routes
# -----------------------------------------------------------------------------

@app.get("/api/plex/status")
def get_plex_status():
    """Get current Plex Media Server connection status, discovered servers, and music libraries."""
    authenticated = plex_client.is_authenticated()
    sections: List[Dict[str, Any]] = []
    error_detail: Optional[str] = None

    if authenticated:
        try:
            sections = plex_client.list_music_sections()
        except Exception as e:
            error_detail = str(e)
            logger.warning(f"Plex connection check warning: {error_detail}")

    return {
        "authenticated": authenticated,
        "server_name": plex_client.server_name,
        "server_url": plex_client.server_url,
        "machine_id": plex_client.machine_id,
        "music_section_id": plex_client.music_section_id,
        "music_sections": sections,
        "servers": plex_client._public_servers_list(),
        "user": plex_client.user_info,
        "error": error_detail,
    }


@app.post("/api/plex/auth/pin")
def start_plex_pin_auth():
    """Start 1-Click Plex OAuth PIN login flow."""
    try:
        return plex_client.start_pin_login()
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/plex/auth/poll")
def poll_plex_pin_auth(pin_id: Optional[int] = Query(None)):
    """Poll Plex PIN status and auto-discover Plex Media Servers upon approval."""
    try:
        return plex_client.poll_pin_login(pin_id=pin_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/plex/connect")
def connect_plex_manual(payload: PlexManualConnectRequest):
    """Connect directly to a Plex Media Server via URL and X-Plex-Token."""
    try:
        res = plex_client.connect_manual(server_url=payload.server_url, token=payload.token)
        sections = []
        try:
            sections = plex_client.list_music_sections()
        except Exception:
            pass
        res["music_sections"] = sections
        res["servers"] = plex_client._public_servers_list()
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/plex/select-server")
def select_plex_server(payload: PlexSelectServerRequest):
    """Switch active Plex Media Server among discovered servers."""
    try:
        res = plex_client.select_server(payload.machine_id)
        res["music_sections"] = plex_client.list_music_sections()
        res["servers"] = plex_client._public_servers_list()
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/plex/music-section")
def set_plex_music_section(payload: PlexMusicSectionRequest):
    """Set preferred Plex music library section for track searches."""
    plex_client.set_music_section(payload.section_id)
    return {"success": True, "music_section_id": plex_client.music_section_id}


@app.post("/api/plex/logout")
def plex_logout():
    """Disconnect Plex Media Server and clear local session."""
    plex_client.logout()
    return {"success": True, "message": "Plex server disconnected."}


@app.get("/api/plex/thumb")
def proxy_plex_thumb(path: str = Query(..., min_length=2)):
    """Proxy Plex cover artwork locally without exposing X-Plex-Token in image URLs."""
    if not plex_client.is_authenticated():
        raise HTTPException(status_code=401, detail="Not connected to Plex.")
    try:
        img_bytes, content_type = plex_client.fetch_thumb_bytes(path)
        return Response(
            content=img_bytes,
            media_type=content_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/plex/stream/{track_id}")
def proxy_plex_audio_stream(track_id: str, request: Request):
    """Stream audio track directly from the user's Plex Media Server for the preview player."""
    if not plex_client.is_authenticated():
        raise HTTPException(status_code=401, detail="Not connected to Plex.")
    try:
        range_hdr = request.headers.get("range")
        upstream = plex_client.open_track_stream(track_id, range_header=range_hdr)
        resp_headers = {}
        for h in ("Content-Range", "Accept-Ranges", "Content-Length"):
            if h in upstream.headers:
                resp_headers[h] = upstream.headers[h]
        if "Accept-Ranges" not in resp_headers:
            resp_headers["Accept-Ranges"] = "bytes"
        media_type = upstream.headers.get("Content-Type", "audio/mpeg")

        def _stream_chunks():
            try:
                for chunk in upstream.iter_content(chunk_size=65536):
                    if chunk:
                        yield chunk
            finally:
                upstream.close()

        return StreamingResponse(
            _stream_chunks(),
            status_code=upstream.status_code,
            media_type=media_type,
            headers=resp_headers,
        )
    except Exception as e:
        detail = str(e)
        status = 404 if "404" in detail or "not found" in detail.lower() or "unavailable" in detail.lower() else 400
        raise HTTPException(status_code=status, detail=detail)



# -----------------------------------------------------------------------------
# Platform-Agnostic Playlist CRUD Routes (/api/{platform}/playlists)
# -----------------------------------------------------------------------------

@app.get("/api/{platform}/playlists")
def list_platform_playlists(platform: str):
    """List playlists from specified platform ('tidal' or 'spotify')."""
    target_client = get_platform_client(platform)
    try:
        return target_client.list_playlists()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/{platform}/playlists")
def create_platform_playlist(platform: str, payload: CreatePlaylistRequest):
    """Create a new playlist on specified platform ('tidal' or 'spotify')."""
    target_client = get_platform_client(platform)
    try:
        return target_client.create_playlist(
            title=payload.name,
            description=payload.description or "",
            public=bool(payload.public),
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/{platform}/playlists/{playlist_id}")
def get_platform_playlist_details(platform: str, playlist_id: str):
    """Get playlist details and tracks from specified platform ('tidal' or 'spotify')."""
    target_client = get_platform_client(platform)
    try:
        return target_client.get_playlist_details(playlist_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.put("/api/{platform}/playlists/{playlist_id}")
@app.patch("/api/{platform}/playlists/{playlist_id}")
def rename_platform_playlist(platform: str, playlist_id: str, payload: RenamePlaylistRequest):
    """Rename a playlist and/or update visibility on specified platform ('tidal' or 'spotify')."""
    target_client = get_platform_client(platform)
    try:
        return target_client.rename_playlist(
            playlist_id=playlist_id,
            new_title=payload.name,
            new_description=payload.description,
            public=payload.public,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/{platform}/playlists/{playlist_id}/visibility")
@app.post("/api/{platform}/playlists/{playlist_id}/visibility")
def set_platform_playlist_visibility(platform: str, playlist_id: str, payload: PlaylistVisibilityRequest):
    """Toggle public/private visibility of a playlist on specified platform."""
    target_client = get_platform_client(platform)
    try:
        return target_client.set_playlist_visibility(playlist_id=playlist_id, public=payload.public)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/{platform}/playlists/{playlist_id}")
def delete_platform_playlist(platform: str, playlist_id: str):
    """Delete a playlist on specified platform ('tidal' or 'spotify')."""
    target_client = get_platform_client(platform)
    try:
        target_client.delete_playlist(playlist_id)
        return {"success": True, "message": f"Playlist {playlist_id} deleted."}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/reorder")
def reorder_platform_track(platform: str, playlist_id: str, payload: ReorderTrackRequest):
    """Reorder track within playlist on specified platform."""
    target_client = get_platform_client(platform)
    try:
        if platform.lower() == "spotify":
            ok = target_client.reorder_tracks(playlist_id, payload.from_index, payload.to_index)
        else:
            ok = target_client.reorder_track(playlist_id, payload.from_index, payload.to_index)
        return {"success": ok, "message": f"Track moved from {payload.from_index} to {payload.to_index}"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/{platform}/playlists/{playlist_id}/tracks")
def remove_platform_tracks(platform: str, playlist_id: str, payload: RemoveTracksRequest):
    """Remove tracks from playlist on specified platform."""
    target_client = get_platform_client(platform)
    try:
        if payload.indices is not None and len(payload.indices) > 0:
            removed = target_client.remove_tracks_by_indices(playlist_id, payload.indices)
        elif payload.track_ids is not None and len(payload.track_ids) > 0:
            if hasattr(target_client, "remove_tracks_by_ids"):
                removed = target_client.remove_tracks_by_ids(playlist_id, payload.track_ids)
            else:
                raise HTTPException(status_code=400, detail="Removal by ID not supported on this platform.")
        else:
            raise HTTPException(status_code=400, detail="Must provide indices or track_ids to remove")
        return {"success": True, "removed_count": removed}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/match-local")
def match_platform_playlist_local(platform: str, playlist_id: str, payload: MatchLocalDirectoryRequest):
    """Scan local directory and find playlist tracks that are locally available."""
    target_client = get_platform_client(platform)
    try:
        details = target_client.get_playlist_details(playlist_id)
        tracks = details.get("tracks", [])
        if not tracks:
            return {
                "scanned_files_count": 0,
                "total_playlist_tracks": 0,
                "matched_count": 0,
                "matches": [],
            }

        local_files = scan_local_directory(payload.directory_path, max_files=payload.max_files or 50000)
        match_result = match_playlist_against_local(tracks, local_files)
        return match_result
    except (FileNotFoundError, NotADirectoryError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/remove-local")
def remove_platform_playlist_local(platform: str, playlist_id: str, payload: RemoveLocalTracksRequest):
    """Remove locally matched tracks by their indices from the playlist."""
    target_client = get_platform_client(platform)
    try:
        removed_count = target_client.remove_tracks_by_indices(playlist_id, payload.indices)
        return {"success": True, "removed_count": removed_count}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/utils/browse-folder")
def browse_folder(payload: Optional[BrowseFolderRequest] = None):
    """Open a native OS directory picker dialog on the host system to select a folder."""
    initial_dir = payload.initial_dir if payload else None
    path = pick_directory_dialog(initial_dir=initial_dir)
    if path:
        return {"success": True, "path": path, "canceled": False}
    return {"success": True, "path": None, "canceled": True}



# -----------------------------------------------------------------------------
# Universal Cross-Platform Transfer Route
# -----------------------------------------------------------------------------

@app.post("/api/transfer/universal")
def universal_transfer(payload: UniversalTransferRequest):
    """
    Universal track transfer:
    - TIDAL -> TIDAL
    - Spotify -> Spotify
    - TIDAL -> Spotify
    - Spotify -> TIDAL
    Supports matching via ISRC (primary) and Title + Artist (secondary).
    """
    try:
        from_p = payload.from_platform.lower().strip()
        to_p = payload.to_platform.lower().strip()
        src_client = get_platform_client(from_p)
        dst_client = get_platform_client(to_p)

        src_details = src_client.get_playlist_details(payload.from_playlist_id)
        dst_details = dst_client.get_playlist_details(payload.to_playlist_id)

        src_tracks = src_details.get("tracks", [])
        selected_tracks = [src_tracks[i] for i in payload.indices if 0 <= i < len(src_tracks)]
        if not selected_tracks:
            raise HTTPException(status_code=400, detail="No valid tracks selected to transfer.")

        # 1. TIDAL -> TIDAL
        if from_p == "tidal" and to_p == "tidal":
            if payload.is_move:
                res = client.move_tracks(
                    from_playlist_id=payload.from_playlist_id,
                    to_playlist_id=payload.to_playlist_id,
                    indices=payload.indices,
                )
            else:
                res = client.copy_tracks(
                    from_playlist_id=payload.from_playlist_id,
                    to_playlist_id=payload.to_playlist_id,
                    indices=payload.indices,
                )
            return {
                "success": True,
                "transferred_count": len(selected_tracks),
                "unmatched_count": 0,
                "unmatched_tracks": [],
                "message": f"Successfully {'moved' if payload.is_move else 'copied'} {len(selected_tracks)} tracks to '{dst_details.get('name')}'!",
            }

        # 2. Spotify -> Spotify
        if from_p == "spotify" and to_p == "spotify":
            uris = [t["uri"] for t in selected_tracks]
            spotify_client.add_tracks(payload.to_playlist_id, uris)
            if payload.is_move:
                spotify_client.remove_tracks_by_indices(payload.from_playlist_id, payload.indices)
            return {
                "success": True,
                "transferred_count": len(selected_tracks),
                "unmatched_count": 0,
                "unmatched_tracks": [],
                "message": f"Successfully {'moved' if payload.is_move else 'copied'} {len(selected_tracks)} tracks to '{dst_details.get('name')}'!",
            }

        # 3. Plex -> Plex
        if from_p == "plex" and to_p == "plex":
            plex_ids = [t["id"] for t in selected_tracks]
            plex_client.add_tracks(payload.to_playlist_id, plex_ids)
            if payload.is_move:
                plex_client.remove_tracks_by_indices(payload.from_playlist_id, payload.indices)
            return {
                "success": True,
                "transferred_count": len(selected_tracks),
                "unmatched_count": 0,
                "unmatched_tracks": [],
                "message": f"Successfully {'moved' if payload.is_move else 'copied'} {len(selected_tracks)} tracks to '{dst_details.get('name')}'!",
            }

        # 4. Any Cross-Platform Transfer (TIDAL <-> Spotify <-> Plex)
        platform_labels = {"tidal": "TIDAL", "spotify": "Spotify", "plex": "Plex"}
        if from_p in platform_labels and to_p in platform_labels and from_p != to_p:
            matched_items: List[str] = []
            matched_src_indices: List[int] = []
            unmatched: List[str] = []

            valid_indices = [i for i in payload.indices if 0 <= i < len(src_tracks)]
            valid_tracks = [src_tracks[i] for i in valid_indices]

            if hasattr(dst_client, "search_tracks_batch") and len(valid_tracks) > 1:
                batch_results = dst_client.search_tracks_batch(valid_tracks)
            else:
                batch_results = [
                    dst_client.search_track(
                        isrc=t.get("isrc"),
                        title=t.get("name"),
                        artist=t.get("artist"),
                    )
                    for t in valid_tracks
                ]

            for src_idx, t, m in zip(valid_indices, valid_tracks, batch_results):
                if m:
                    item_ref = m["uri"] if to_p == "spotify" else str(m["id"])
                    matched_items.append(item_ref)
                    matched_src_indices.append(src_idx)
                else:
                    unmatched.append(f"{t.get('name')} - {t.get('artist')}")

            if matched_items:
                dst_client.add_tracks(payload.to_playlist_id, matched_items)
                if payload.is_move:
                    # Only remove tracks from source that actually transferred to destination!
                    src_client.remove_tracks_by_indices(payload.from_playlist_id, matched_src_indices)

            to_label = platform_labels[to_p]
            msg = f"Transferred {len(matched_items)} of {len(selected_tracks)} tracks to {to_label} playlist '{dst_details.get('name')}'."
            if unmatched:
                msg += f" ({len(unmatched)} unmatched)"

            return {
                "success": bool(matched_items),
                "transferred_count": len(matched_items),
                "unmatched_count": len(unmatched),
                "unmatched_tracks": unmatched,
                "message": msg,
            }

        raise HTTPException(status_code=400, detail=f"Unsupported transfer from {from_p} to {to_p}")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# Playlist Basic CRUD Routes
# -----------------------------------------------------------------------------

@app.get("/api/playlists")
def list_playlists():
    """List all personal playlists."""
    ensure_authenticated()
    try:
        return client.list_playlists()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/playlists")
def create_playlist(payload: CreatePlaylistRequest):
    """Create a new playlist."""
    ensure_authenticated()
    try:
        return client.create_playlist(
            title=payload.name,
            description=payload.description or "",
            public=bool(payload.public),
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/playlists/{playlist_id}")
def get_playlist_details(playlist_id: str):
    """Get playlist details and full list of tracks."""
    ensure_authenticated()
    try:
        return client.get_playlist_details(playlist_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.put("/api/playlists/{playlist_id}")
@app.patch("/api/playlists/{playlist_id}")
def rename_playlist(playlist_id: str, payload: RenamePlaylistRequest):
    """Rename a playlist and/or update its description and visibility."""
    ensure_authenticated()
    try:
        return client.rename_playlist(
            playlist_id=playlist_id,
            new_title=payload.name,
            new_description=payload.description,
            public=payload.public,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.put("/api/playlists/{playlist_id}/visibility")
@app.post("/api/playlists/{playlist_id}/visibility")
def set_playlist_visibility(playlist_id: str, payload: PlaylistVisibilityRequest):
    """Set playlist visibility to public or private."""
    ensure_authenticated()
    try:
        return client.set_playlist_visibility(playlist_id=playlist_id, public=payload.public)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/playlists/{playlist_id}")
def delete_playlist(playlist_id: str):
    """Delete a user playlist."""
    ensure_authenticated()
    try:
        client.delete_playlist(playlist_id)
        return {"success": True, "message": f"Playlist {playlist_id} deleted."}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# Track Operations Routes (Copy, Move, Remove, Split)
# -----------------------------------------------------------------------------

@app.post("/api/playlists/copy")
def copy_tracks(payload: TrackOperationRequest):
    """Copy selected tracks from one playlist to another."""
    ensure_authenticated()
    try:
        return client.copy_tracks(
            from_playlist_id=payload.from_id,
            to_playlist_id=payload.to_id,
            indices=payload.indices,
            track_ids=payload.track_ids,
            allow_duplicates=payload.allow_duplicates if payload.allow_duplicates is not None else True,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/playlists/move")
def move_tracks(payload: TrackOperationRequest):
    """Move selected tracks from one playlist to another."""
    ensure_authenticated()
    try:
        return client.move_tracks(
            from_playlist_id=payload.from_id,
            to_playlist_id=payload.to_id,
            indices=payload.indices,
            track_ids=payload.track_ids,
            allow_duplicates=payload.allow_duplicates if payload.allow_duplicates is not None else True,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/playlists/{playlist_id}/tracks")
def remove_tracks(playlist_id: str, payload: RemoveTracksRequest):
    """Remove tracks by indices or track IDs."""
    ensure_authenticated()
    try:
        if payload.indices is not None and len(payload.indices) > 0:
            client.remove_tracks_by_indices(playlist_id, payload.indices)
        elif payload.track_ids is not None and len(payload.track_ids) > 0:
            client.remove_tracks_by_ids(playlist_id, payload.track_ids)
        else:
            raise HTTPException(status_code=400, detail="Must provide indices or track_ids")
        return {"success": True, "message": "Tracks removed."}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/playlists/{playlist_id}/match-local")
def match_playlist_local(playlist_id: str, payload: MatchLocalDirectoryRequest):
    """Legacy route: Match local tracks against TIDAL playlist."""
    return match_platform_playlist_local("tidal", playlist_id, payload)


@app.post("/api/playlists/{playlist_id}/remove-local")
def remove_playlist_local(playlist_id: str, payload: RemoveLocalTracksRequest):
    """Legacy route: Remove locally available tracks from TIDAL playlist."""
    return remove_platform_playlist_local("tidal", playlist_id, payload)



@app.post("/api/playlists/{playlist_id}/split")
def split_playlist(playlist_id: str, payload: SplitPlaylistRequest):
    """Split a playlist into chunks of max 99 tracks with numerical suffixes."""
    ensure_authenticated()
    try:
        max_tracks = payload.max_tracks or 99
        rename_original = payload.rename_original if payload.rename_original is not None else True
        result = client.split_playlist(
            playlist_id=playlist_id,
            max_tracks=max_tracks,
            rename_original=rename_original,
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# 1. Duplicate Finder & Cleaner Routes
# -----------------------------------------------------------------------------

@app.get("/api/{platform}/playlists/{playlist_id}/duplicates")
def get_platform_duplicates(platform: str, playlist_id: str):
    """Find duplicate tracks in a playlist (TIDAL or Spotify)."""
    target_client = get_platform_client(platform)
    try:
        if hasattr(target_client, "find_duplicates"):
            return target_client.find_duplicates(playlist_id)
        raise HTTPException(status_code=400, detail=f"Duplicates not supported on {platform}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/duplicates/clean")
def clean_platform_duplicates(platform: str, playlist_id: str, payload: Optional[CleanDuplicatesRequest] = None):
    """Remove duplicate tracks in a playlist, either all or specific selected indices."""
    target_client = get_platform_client(platform)
    indices = payload.indices if payload else None
    try:
        if hasattr(target_client, "clean_duplicates"):
            return target_client.clean_duplicates(playlist_id, indices=indices)
        raise HTTPException(status_code=400, detail=f"Duplicates not supported on {platform}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/playlists/{playlist_id}/duplicates")
def get_duplicates(playlist_id: str):
    """Legacy route: Find duplicate tracks in TIDAL playlist."""
    return get_platform_duplicates("tidal", playlist_id)


@app.post("/api/playlists/{playlist_id}/duplicates/clean")
def clean_duplicates(playlist_id: str, payload: Optional[CleanDuplicatesRequest] = None):
    """Legacy route: Remove duplicate tracks in TIDAL playlist."""
    return clean_platform_duplicates("tidal", playlist_id, payload)


# -----------------------------------------------------------------------------
# 2. Backup & Export / Import Routes
# -----------------------------------------------------------------------------

def _format_generic_playlist_export(details: Dict[str, Any], format_type: str = "json"):
    """Format any platform's playlist details into JSON, CSV, or M3U8 export bytes."""
    raw_name = details.get("name") or "playlist"
    safe_name = re.sub(r"[^\w\-_\. ]", "_", raw_name).strip() or "playlist"
    tracks = details.get("tracks", [])
    platform = details.get("platform", "tidal")

    if format_type == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["index", "id", "title", "artist", "album", "duration", "duration_formatted", "isrc", "platform"])
        for t in tracks:
            writer.writerow([
                t.get("index", 0) + 1,
                t.get("id", ""),
                t.get("name", ""),
                t.get("artist", ""),
                t.get("album", ""),
                t.get("duration", 0),
                t.get("duration_formatted", ""),
                t.get("isrc") or "",
                platform,
            ])
        return out.getvalue(), "text/csv; charset=utf-8", f"{safe_name}.csv"

    elif format_type == "m3u":
        lines = ["#EXTM3U", f"#PLAYLIST:{raw_name}"]
        for t in tracks:
            dur = t.get("duration", -1)
            artist = t.get("artist", "Unknown Artist")
            title = t.get("name", "Unknown Title")
            lines.append(f"#EXTINF:{dur},{artist} - {title}")
            if platform == "tidal":
                lines.append(f"#TIDAL-ID:{t.get('id')}")
                lines.append(f"https://listen.tidal.com/track/{t.get('id')}")
            elif platform == "spotify":
                lines.append(f"https://open.spotify.com/track/{t.get('id')}")
            else:
                lines.append(f"#PLEX-ID:{t.get('id')}")
                lines.append(f"{artist} - {title}.mp3")
        return "\n".join(lines) + "\n", "audio/x-mpegurl; charset=utf-8", f"{safe_name}.m3u8"

    export_data = {
        "exported_at": "",
        "platform": platform,
        "playlist": {
            "id": details.get("id"),
            "name": raw_name,
            "description": details.get("description", ""),
            "num_tracks": len(tracks),
            "duration": details.get("duration"),
            "duration_formatted": details.get("duration_formatted"),
        },
        "tracks": tracks,
    }
    return json.dumps(export_data, indent=2), "application/json", f"{safe_name}.json"


@app.get("/api/{platform}/playlists/{playlist_id}/export")
def export_platform_playlist(platform: str, playlist_id: str, format: str = Query("json", pattern="^(json|csv|m3u)$")):
    """Download a playlist backup from TIDAL, Spotify, or Plex as JSON, CSV, or M3U8."""
    target_client = get_platform_client(platform)
    try:
        if platform.lower() == "tidal" and hasattr(target_client, "export_playlist"):
            content, mime, filename = target_client.export_playlist(playlist_id, format_type=format)
        else:
            details = target_client.get_playlist_details(playlist_id)
            content, mime, filename = _format_generic_playlist_export(details, format_type=format)
        return Response(
            content=content,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/playlists/{playlist_id}/export")
def export_playlist(playlist_id: str, format: str = Query("json", pattern="^(json|csv|m3u)$")):
    """Download a playlist backup as JSON, CSV, or M3U."""
    ensure_authenticated()
    try:
        content, mime, filename = client.export_playlist(playlist_id, format_type=format)
        return Response(
            content=content,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/split")
def split_platform_playlist(platform: str, playlist_id: str, payload: SplitPlaylistRequest):
    """Split a playlist on TIDAL or Plex into chunks of max 99 tracks."""
    target_client = get_platform_client(platform)
    try:
        if not hasattr(target_client, "split_playlist"):
            raise HTTPException(status_code=400, detail=f"Auto-split is not supported on {platform}.")
        return target_client.split_playlist(
            playlist_id=playlist_id,
            max_tracks=payload.max_tracks or 99,
            rename_original=payload.rename_original if payload.rename_original is not None else True,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/shuffle")
def shuffle_platform_playlist(platform: str, playlist_id: str):
    """Shuffle playlist tracks on TIDAL or Plex."""
    target_client = get_platform_client(platform)
    try:
        if not hasattr(target_client, "shuffle_playlist"):
            raise HTTPException(status_code=400, detail=f"Cloud shuffle is not supported on {platform}.")
        return target_client.shuffle_playlist(playlist_id)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/sort")
def sort_platform_playlist(platform: str, playlist_id: str, payload: SortPlaylistRequest):
    """Permanently save sorted playlist order on TIDAL or Plex."""
    target_client = get_platform_client(platform)
    try:
        if not hasattr(target_client, "reorder_playlist_sorted"):
            raise HTTPException(status_code=400, detail=f"Permanent save-order is not supported on {platform}.")
        return target_client.reorder_playlist_sorted(
            playlist_id=playlist_id,
            sort_by=payload.sort_by,
            ascending=payload.ascending if payload.ascending is not None else True,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/{platform}/playlists/{playlist_id}/add-matched")
def add_matched_track_to_platform_playlist(platform: str, playlist_id: str, payload: AddMatchedTrackRequest):
    """Match and add a single track (e.g. from Cmd+K catalog search) into a TIDAL, Spotify, or Plex playlist."""
    p = platform.lower().strip()
    target_client = get_platform_client(p)
    try:
        if p == "tidal" and payload.track_id:
            target_client.add_tracks(playlist_id, [str(payload.track_id)], allow_duplicates=True)
            return {"success": True, "matched_name": payload.title}

        m = target_client.search_track(
            isrc=payload.isrc,
            title=payload.title,
            artist=payload.artist,
        )
        if not m:
            raise HTTPException(
                status_code=404,
                detail=f"Could not find '{payload.title} - {payload.artist}' on {p.upper()}.",
            )
        ref = m["uri"] if p == "spotify" else str(m["id"])
        target_client.add_tracks(playlist_id, [ref])
        return {"success": True, "matched_name": m.get("name") or payload.title}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/{platform}/tracks/{track_id}/preview")
def get_platform_track_preview(platform: str, track_id: str):
    """Get audio preview / stream URL for TIDAL or Plex track."""
    target_client = get_platform_client(platform)
    try:
        if hasattr(target_client, "get_track_preview"):
            return target_client.get_track_preview(track_id)
        raise HTTPException(status_code=400, detail=f"Preview endpoint not available on {platform}.")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


def _import_playlist_to_external_platform(platform: str, payload: ImportPlaylistRequest) -> Dict[str, Any]:
    """Import CSV, JSON, or M3U tracks into a Plex or Spotify playlist via catalog/library matching."""
    target_client = get_platform_client(platform)
    raw = (payload.content or "").strip().lstrip("\ufeff")
    if not raw:
        raise ValueError("Imported file content is empty.")

    fmt = (payload.format_type or "auto").lower()
    parsed_title = payload.title or "Imported Playlist"
    candidates: List[Dict[str, Any]] = []

    if fmt == "auto":
        if raw.startswith("{") or raw.startswith("["):
            fmt = "json"
        elif raw.startswith("#EXTM3U") or raw.startswith("#EXTINF"):
            fmt = "m3u"
        else:
            fmt = "csv"

    if fmt == "json":
        data = json.loads(raw)
        raw_items = data.get("tracks", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        if isinstance(data, dict):
            parsed_title = payload.title or data.get("playlist", {}).get("name") or data.get("title") or parsed_title
        is_same_platform = isinstance(data, dict) and data.get("platform") == platform
        for item in raw_items:
            if isinstance(item, dict):
                direct_id = str(item.get("id") or "").strip() if is_same_platform else ""
                candidates.append({
                    "id": direct_id,
                    "isrc": str(item.get("isrc") or "").strip(),
                    "title": str(item.get("title") or item.get("titel") or item.get("name") or "").strip(),
                    "artist": str(item.get("artist") or item.get("interpret") or "").strip(),
                })
    elif fmt == "m3u":
        last_title, last_artist = "", ""
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            if platform == "plex" and line.startswith("#PLEX-ID:"):
                pid = line.replace("#PLEX-ID:", "", 1).strip()
                if pid:
                    candidates.append({"id": pid, "isrc": "", "title": "", "artist": ""})
                last_title = last_artist = ""
            elif line.startswith("#EXTINF:"):
                info = line.split(",", 1)
                if len(info) > 1:
                    meta = info[1].strip()
                    if " - " in meta:
                        last_artist, last_title = [p.strip() for p in meta.split(" - ", 1)]
                    else:
                        last_artist, last_title = "", meta
            elif not line.startswith("#") and last_title:
                candidates.append({"id": "", "isrc": "", "title": last_title, "artist": last_artist})
                last_title = last_artist = ""
    else:
        sample_lines = [l for l in raw.splitlines() if l.strip()]
        delim = ","
        if sample_lines:
            first_l = sample_lines[0]
            if "\t" in first_l and first_l.count("\t") >= first_l.count(","):
                delim = "\t"
            elif ";" in first_l and first_l.count(";") >= first_l.count(","):
                delim = ";"
        rows = [r for r in csv.reader(io.StringIO(raw), delimiter=delim) if any(c.strip() for c in r)]
        if rows:
            norm_hdr = [re.sub(r"[_\-\s]+", " ", c.strip().lower()) for c in rows[0]]
            title_syns = {"title", "titel", "titelname", "track", "track name", "song", "song name", "name", "lied"}
            artist_syns = {"artist", "artists", "artist name", "interpret", "künstler", "kuenstler", "band"}
            isrc_syns = {"isrc", "isrc code"}
            t_col = next((i for i, c in enumerate(norm_hdr) if c in title_syns), -1)
            a_col = next((i for i, c in enumerate(norm_hdr) if c in artist_syns), -1)
            i_col = next((i for i, c in enumerate(norm_hdr) if c in isrc_syns), -1)
            has_hdr = any(c != -1 for c in (t_col, a_col, i_col))
            data_rows = rows[1:] if has_hdr else rows
            if not has_hdr:
                t_col = 0
                a_col = 1 if len(rows[0]) >= 2 else -1
            for r in data_rows:
                tv = r[t_col].strip() if t_col != -1 and len(r) > t_col else ""
                av = r[a_col].strip() if a_col != -1 and len(r) > a_col else ""
                iv = r[i_col].strip() if i_col != -1 and len(r) > i_col else ""
                if not av and " - " in tv:
                    av, tv = [p.strip() for p in tv.split(" - ", 1)]
                candidates.append({"id": "", "isrc": iv, "title": tv, "artist": av})

    matched_refs: List[str] = []
    unmatched: List[str] = []

    to_search_indices: List[int] = []
    to_search_items: List[Dict[str, Any]] = []
    resolved_by_idx: Dict[int, Optional[Dict[str, Any]]] = {}

    for idx, c in enumerate(candidates):
        if c["id"]:
            continue
        to_search_indices.append(idx)
        to_search_items.append({"isrc": c["isrc"] or None, "title": c["title"] or None, "artist": c["artist"] or None})

    if to_search_items:
        if hasattr(target_client, "search_tracks_batch") and len(to_search_items) > 1:
            batch_hits = target_client.search_tracks_batch(to_search_items)
        else:
            batch_hits = [
                target_client.search_track(isrc=it["isrc"], title=it["title"], artist=it["artist"])
                for it in to_search_items
            ]
        for idx, hit in zip(to_search_indices, batch_hits):
            resolved_by_idx[idx] = hit

    for idx, c in enumerate(candidates):
        if c["id"]:
            matched_refs.append(f"spotify:track:{c['id']}" if platform == "spotify" else c["id"])
            continue
        m = resolved_by_idx.get(idx)
        if m:
            matched_refs.append(m["uri"] if platform == "spotify" else str(m["id"]))
        else:
            desc = f"{c['artist']} - {c['title']}" if (c["artist"] and c["title"]) else (c["title"] or c["isrc"])
            if desc:
                unmatched.append(desc)

    if not matched_refs:
        if unmatched:
            raise ValueError(f"No matching tracks found on {platform.upper()} for {len(unmatched)} item(s) (e.g. '{unmatched[0]}').")
        raise ValueError("No valid tracks could be found in the imported file.")

    if payload.target_playlist_id:
        details = target_client.get_playlist_details(payload.target_playlist_id)
        target_client.add_tracks(payload.target_playlist_id, matched_refs)
        return {
            "success": True,
            "playlist_id": payload.target_playlist_id,
            "title": details.get("name") or parsed_title,
            "imported_tracks_count": len(matched_refs),
            "unmatched_count": len(unmatched),
            "unmatched_tracks": unmatched[:50],
            "platform": platform,
            "mode": "appended",
        }

    new_pl = target_client.create_playlist(
        title=parsed_title,
        description=payload.description or "Imported via TIDAL Playlist Manager",
    )
    target_client.add_tracks(new_pl["id"], matched_refs)
    return {
        "success": True,
        "playlist_id": new_pl["id"],
        "title": parsed_title,
        "imported_tracks_count": len(matched_refs),
        "unmatched_count": len(unmatched),
        "unmatched_tracks": unmatched[:50],
        "platform": platform,
        "mode": "created",
    }


@app.post("/api/playlists/import")
def import_playlist(payload: ImportPlaylistRequest):
    """Import a playlist from uploaded JSON, CSV, or M3U content into TIDAL, Spotify, or Plex."""
    platform = (payload.platform or "tidal").lower().strip()
    if platform in ("plex", "spotify"):
        try:
            return _import_playlist_to_external_platform(platform, payload)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    ensure_authenticated()
    try:
        return client.import_playlist(
            title=payload.title,
            file_content=payload.content,
            format_type=payload.format_type or "auto",
            description=payload.description or "Imported via TIDAL Playlist Manager",
            target_playlist_id=payload.target_playlist_id,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# 3. Merge & Shuffle Routes
# -----------------------------------------------------------------------------

@app.post("/api/playlists/merge")
def merge_playlists(payload: MergePlaylistsRequest):
    """Merge multiple playlists into a new playlist."""
    ensure_authenticated()
    try:
        return client.merge_playlists(
            source_ids=payload.source_ids,
            target_title=payload.target_title,
            target_description=payload.target_description or "",
            deduplicate=payload.deduplicate if payload.deduplicate is not None else True,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/playlists/{playlist_id}/shuffle")
def shuffle_playlist(playlist_id: str):
    """Shuffle playlist tracks in random cloud order."""
    ensure_authenticated()
    try:
        return client.shuffle_playlist(playlist_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# 4. Sorting & Reordering Routes
# -----------------------------------------------------------------------------

@app.post("/api/playlists/{playlist_id}/reorder")
def reorder_track(playlist_id: str, payload: ReorderTrackRequest):
    """Reorder a track within a playlist by moving it from from_index to to_index."""
    ensure_authenticated()
    try:
        ok = client.reorder_track(playlist_id, payload.from_index, payload.to_index)
        return {"success": ok, "message": f"Track moved from index {payload.from_index} to {payload.to_index}"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/playlists/{playlist_id}/sort")
def sort_playlist(playlist_id: str, payload: SortPlaylistRequest):
    """Permanently sort playlist on TIDAL."""
    ensure_authenticated()
    try:
        return client.reorder_playlist_sorted(
            playlist_id=playlist_id,
            sort_by=payload.sort_by,
            ascending=payload.ascending if payload.ascending is not None else True,
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# 5. Audio Preview & 7. Catalog Search Routes
# -----------------------------------------------------------------------------

@app.get("/api/search")
def search_catalog(q: str = Query(..., min_length=1), limit: int = Query(30, ge=1, le=100)):
    """Search TIDAL catalog for tracks."""
    ensure_authenticated()
    try:
        return client.search_catalog(query=q, limit=limit)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/tracks/{track_id}/preview")
def get_track_preview(track_id: str):
    """Get direct audio stream URL or preview link for a track."""
    ensure_authenticated()
    try:
        return client.get_track_preview(track_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


# -----------------------------------------------------------------------------
# Static Frontend Serving
# -----------------------------------------------------------------------------

import sys

if hasattr(sys, "_MEIPASS"):
    static_dir = Path(sys._MEIPASS) / "tidal_manager" / "static"
    if not static_dir.exists():
        static_dir = Path(sys._MEIPASS) / "static"
else:
    static_dir = Path(__file__).resolve().parent / "static"

if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    @app.get("/")
    def serve_frontend():
        index_file = static_dir / "index.html"
        if index_file.exists():
            return FileResponse(index_file, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return {"message": "Frontend not found"}
