"""Unit and API integration tests for Plex Media Server / Plexamp playlist support."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from tidal_manager.plex_client import PlexAuthError, PlexClient, PlexError
from tidal_manager.server import app, client, plex_client, spotify_client


class TestPlexClient(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.session_file = Path(self.tmp_dir.name) / ".plex_session.json"
        self.plex = PlexClient(session_file=self.session_file)

    def tearDown(self):
        self.tmp_dir.cleanup()

    @patch("tidal_manager.plex_client.requests.get")
    def test_connect_manual_and_persistence(self, mock_get):
        root_resp = MagicMock(ok=True, status_code=200)
        root_resp.json.return_value = {
            "MediaContainer": {
                "friendlyName": "Home NAS Plex",
                "machineIdentifier": "mach-12345",
            }
        }
        user_resp = MagicMock(ok=True, status_code=200)
        user_resp.json.return_value = {"id": 42, "username": "plexfan", "email": "plex@example.com"}

        mock_get.side_effect = [root_resp, user_resp]

        res = self.plex.connect_manual("192.168.1.50", "tok-secret-999")
        self.assertTrue(res["authenticated"])
        self.assertEqual(res["server_name"], "Home NAS Plex")
        self.assertEqual(res["server_url"], "http://192.168.1.50:32400")
        self.assertEqual(res["machine_id"], "mach-12345")
        self.assertTrue(self.session_file.exists())

        # Reload into fresh client
        reloaded = PlexClient(session_file=self.session_file)
        self.assertTrue(reloaded.is_authenticated())
        self.assertEqual(reloaded.server_name, "Home NAS Plex")
        self.assertEqual(reloaded.machine_id, "mach-12345")

    @patch("tidal_manager.plex_client.requests.post")
    def test_start_pin_login(self, mock_post):
        pin_resp = MagicMock(ok=True, status_code=201)
        pin_resp.json.return_value = {"id": 888, "code": "ABCD"}
        mock_post.return_value = pin_resp

        res = self.plex.start_pin_login()
        self.assertEqual(res["pin_id"], 888)
        self.assertEqual(res["code"], "ABCD")
        self.assertIn("app.plex.tv/auth", res["auth_url"])

    def test_list_and_get_playlist_details(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        def fake_request(method, endpoint, **kwargs):
            resp = MagicMock(ok=True, status_code=200)
            if endpoint == "/playlists":
                resp.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [
                            {
                                "ratingKey": "501",
                                "title": "FLAC Favorites",
                                "summary": "Hi-Res local collection",
                                "leafCount": 2,
                                "duration": 420000,
                                "smart": False,
                                "composite": "/playlists/501/composite/123",
                            }
                        ]
                    }
                }
            elif endpoint == "/playlists/501":
                resp.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [
                            {
                                "ratingKey": "501",
                                "title": "FLAC Favorites",
                                "summary": "Hi-Res local collection",
                                "leafCount": 2,
                                "duration": 420000,
                                "smart": False,
                            }
                        ]
                    }
                }
            elif endpoint == "/playlists/501/items":
                resp.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [
                            {
                                "ratingKey": "9001",
                                "playlistItemID": 11,
                                "title": "Get Lucky",
                                "originalTitle": "Daft Punk",
                                "grandparentTitle": "Various Artists",
                                "parentTitle": "Summer Comp",
                                "duration": 248000,
                                "thumb": "/library/metadata/9001/thumb/1",
                            },
                            {
                                "ratingKey": "9002",
                                "playlistItemID": 12,
                                "title": "Nightcall",
                                "grandparentTitle": "Kavinsky",
                                "parentTitle": "OutRun",
                                "duration": 258000,
                            },
                        ]
                    }
                }
            return resp

        self.plex._request = MagicMock(side_effect=fake_request)

        pls = self.plex.list_playlists()
        self.assertEqual(len(pls), 1)
        self.assertEqual(pls[0]["name"], "FLAC Favorites")
        self.assertEqual(pls[0]["platform"], "plex")
        self.assertIn("/api/plex/thumb", pls[0]["image"])

        details = self.plex.get_playlist_details("501")
        self.assertEqual(details["num_tracks"], 2)
        # Various Artists compilation track should use originalTitle ("Daft Punk")
        self.assertEqual(details["tracks"][0]["artist"], "Daft Punk")
        self.assertEqual(details["tracks"][0]["playlist_item_id"], 11)
        self.assertEqual(details["tracks"][1]["artist"], "Kavinsky")

    def test_search_track_strict_local_matching(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        self.plex.search_catalog = MagicMock(return_value=[
            {"id": "101", "name": "Completely Different Song", "artist": "Other Band", "album": "X", "duration": 200},
            {"id": "102", "name": "Bohemian Rhapsody (Remastered 2011)", "artist": "Queen", "album": "A Night at the Opera", "duration": 355},
        ])

        hit = self.plex.search_track(title="Bohemian Rhapsody", artist="Queen")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["id"], "102")

        # Non-existent artist should NOT false-match Queen's Bohemian Rhapsody
        miss = self.plex.search_track(title="Bohemian Rhapsody", artist="Daft Punk")
        self.assertIsNone(miss)

    def test_search_track_curly_apostrophe_fragment_and_clean_404(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        # Simulate Plex SQLite missing ASCII "'" on first query, then finding curly "’" on fragment query
        def fake_search_catalog(q, limit=60, title_only=False):
            if "'" in q:
                return []
            return [
                {
                    "id": "323177",
                    "name": "(I Saw Santa) Rockin’ Around the Christmas Tree",
                    "artist": "The Beach Boys",
                    "album": "Christmas With the Beach Boys",
                    "duration": 142,
                }
            ]

        self.plex.search_catalog = MagicMock(side_effect=fake_search_catalog)
        hit = self.plex.search_track(title="Rockin' Around the Christmas Tree", artist="Beach Boys")
        self.assertIsNotNone(hit)
        self.assertEqual(hit["id"], "323177")

        # Verify 404 HTML response is sanitized without raw <html> tags
        resp_404 = MagicMock(ok=False, status_code=404, text="<html><head><title>Not Found</title></head><body><h1>404 Not Found</h1></body></html>")
        self.plex._get_http_session().request = MagicMock(return_value=resp_404)
        with self.assertRaises(PlexError) as ctx:
            self.plex._request("GET", "/playlists/bad-uuid")
        self.assertNotIn("<html>", str(ctx.exception))
        self.assertIn("404", str(ctx.exception))

        # Verify path traversal / protocol-relative URL guard on fetch_thumb_bytes
        for bad_path in ["//evil.com/img.jpg", "/playlists/../secret", "http://evil.com/a.jpg"]:
            with self.assertRaises(PlexError):
                self.plex.fetch_thumb_bytes(bad_path)

    def test_artist_resolution_without_original_title_and_tope_and_filename_fallback(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        # Case 1: Normal album track — originalTitle is None, only grandparentTitle (Artist/AlbumArtist), parentTitle (Album), title, year
        t_normal = self.plex._format_plex_track(0, {
            "ratingKey": "10",
            "title": "Hotel California",
            "originalTitle": None,
            "grandparentTitle": "Eagles",
            "parentTitle": "Hotel California",
            "year": 1976,
            "Media": [{"audioCodec": "flac", "bitrate": 950}],
        })
        self.assertEqual(t_normal["artist"], "Eagles")
        self.assertEqual(t_normal["year"], 1976)

        # Case 2: Both originalTitle and grandparentTitle missing — parentTitle (Album) must NOT leak into artist!
        t_untagged = self.plex._format_plex_track(1, {
            "ratingKey": "11",
            "title": "Mystery Track",
            "originalTitle": None,
            "grandparentTitle": None,
            "parentTitle": "Some Album Name",
        })
        self.assertEqual(t_untagged["artist"], "Unknown Artist")

        # Case 3: Cover album where ID3 TOPE populated originalTitle ("Irving Berlin") while Album Artist is "Michael Bublé"
        t_tope = self.plex._format_plex_track(2, {
            "ratingKey": "12",
            "title": "White Christmas",
            "originalTitle": "Irving Berlin",
            "grandparentTitle": "Michael Bublé",
            "parentTitle": "Christmas",
            "parentYear": 2011,
            "Media": [{"audioCodec": "flac", "bitrate": None}],
        })
        self.assertIn("Michael Bublé", t_tope["artist_candidates"])
        self.assertEqual(t_tope["year"], 2011)

        # Case 4: Various Artists compilation with empty originalTitle, artist only in filename
        t_va_file = self.plex._format_plex_track(3, {
            "ratingKey": "13",
            "title": "Jingle Bell Rock",
            "originalTitle": "",
            "grandparentTitle": "Various Artists",
            "parentTitle": "Xmas Hits",
            "Media": [{"audioCodec": "flac", "Part": [{"file": "/share/Music/Xmas/04 - Bobby Helms - Jingle Bell Rock.flac"}]}],
        })
        self.assertEqual(t_va_file["artist"], "Bobby Helms")

        # Verify search_track matches both Michael Bublé (via grandparentTitle candidate) and Bobby Helms (via filename candidate)!
        self.plex.search_catalog = MagicMock(return_value=[t_tope, t_va_file])
        hit_buble = self.plex.search_track(title="White Christmas", artist="Michael Buble")
        self.assertIsNotNone(hit_buble)
        self.assertEqual(hit_buble["id"], "12")

        hit_helms = self.plex.search_track(title="Jingle Bell Rock", artist="Bobby Helms")
        self.assertIsNotNone(hit_helms)
        self.assertEqual(hit_helms["id"], "13")

    def test_search_track_prefers_highest_audio_quality_and_handles_radio_edition(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        # Multiple copies of the same song: 128k MP3, 192k MP3, 192k OGG, and FLAC (with bitrate=None as Plex often omits bitrate on FLAC)
        raw_items = [
            {"ratingKey": "1", "title": "Last Christmas", "grandparentTitle": "Wham!", "Media": [{"audioCodec": "mp3", "bitrate": 128}]},
            {"ratingKey": "2", "title": "Last Christmas (Live)", "grandparentTitle": "Wham!", "Media": [{"audioCodec": "flac", "bitrate": None}]},
            {"ratingKey": "3", "title": "Last Christmas", "grandparentTitle": "Wham!", "Media": [{"audioCodec": "mp3", "bitrate": 192}]},
            {"ratingKey": "4", "title": "Last Christmas (Remastered)", "grandparentTitle": "Wham!", "Media": [{"audioCodec": "flac", "bitrate": None}]},
        ]
        formatted_candidates = [self.plex._format_plex_track(i, it) for i, it in enumerate(raw_items)]
        self.plex.search_catalog = MagicMock(return_value=formatted_candidates)

        # Querying with "(Radio Edition)" and accented/varied spelling should match studio/remaster FLAC ("4") over 128k/192k MP3 AND over "(Live)"!
        best = self.plex.search_track(title="Last Christmas (Radio Edition)", artist="Wham!")
        self.assertIsNotNone(best)
        self.assertEqual(best["id"], "4")
        self.assertEqual(best["audio_quality"], "FLAC")

        # If the user explicitly searches for the Live version, "(Live)" ("2") wins!
        best_live = self.plex.search_track(title="Last Christmas (Live)", artist="Wham!")
        self.assertIsNotNone(best_live)
        self.assertEqual(best_live["id"], "2")

    def test_add_remove_and_reorder_plex_tracks(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-xyz"

        self.plex._request = MagicMock(return_value=MagicMock(ok=True, status_code=200))
        added = self.plex.add_tracks("501", ["plex:track:9001", "9002"])
        self.assertEqual(added, 2)
        call_kwargs = self.plex._request.call_args[1]
        self.assertEqual(
            call_kwargs["params"]["uri"],
            "server://mach-xyz/com.plexapp.plugins.library/library/metadata/9001,9002",
        )

        # Mock get_playlist_details for remove and reorder
        self.plex.get_playlist_details = MagicMock(return_value={
            "id": "501",
            "name": "Mix",
            "smart": False,
            "tracks": [
                {"index": 0, "id": "9001", "playlist_item_id": 71, "name": "A", "artist": "X"},
                {"index": 1, "id": "9002", "playlist_item_id": 72, "name": "B", "artist": "Y"},
                {"index": 2, "id": "9003", "playlist_item_id": 73, "name": "C", "artist": "Z"},
            ],
        })

        self.plex._request.reset_mock()
        ok = self.plex.reorder_track("501", 0, 2)
        self.assertTrue(ok)
        self.plex._request.assert_called_once_with(
            "PUT",
            "/playlists/501/items/71/move",
            params={"after": 73},
        )

        self.plex._request.reset_mock()
        removed = self.plex.remove_tracks_by_indices("501", [1])
        self.assertEqual(removed, 1)
        self.plex._request.assert_called_once_with("DELETE", "/playlists/501/items/72")

    def test_search_track_skips_404_ghost_parts_and_picks_live_file(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        raw_items = [
            {
                "ratingKey": "ghost_flac",
                "title": "White Christmas",
                "grandparentTitle": "Bing Crosby",
                "Media": [{"audioCodec": "flac", "Part": [{"key": "/library/parts/111/stale.flac"}]}],
            },
            {
                "ratingKey": "live_ogg",
                "title": "White Christmas",
                "grandparentTitle": "Bing Crosby",
                "Media": [{"audioCodec": "vorbis", "bitrate": 192, "Part": [{"key": "/library/parts/222/live.ogg"}]}],
            },
        ]
        formatted = [self.plex._format_plex_track(i, it) for i, it in enumerate(raw_items)]
        self.plex.search_catalog = MagicMock(return_value=formatted)
        self.plex._is_part_accessible = MagicMock(
            side_effect=lambda pk: pk == "/library/parts/222/live.ogg"
        )

        winner = self.plex.search_track(title="White Christmas", artist="Bing Crosby")
        self.assertIsNotNone(winner)
        self.assertEqual(winner["id"], "live_ogg")

    def test_open_track_stream_auto_recovers_404_ghost_and_transcodes_alac(self):
        self.plex.server_url = "http://127.0.0.1:32400"
        self.plex.server_token = "tok-1"
        self.plex.machine_id = "mach-1"

        live_stream_resp = MagicMock(ok=True, status_code=206, headers={"Content-Type": "application/octet-stream"})

        def fake_request(method, endpoint, **kwargs):
            if endpoint == "/library/metadata/266975":
                r = MagicMock(ok=True, status_code=200)
                r.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [{
                            "ratingKey": "266975",
                            "title": "White Christmas",
                            "originalTitle": "Bing Crosby",
                            "grandparentTitle": "Various Artists",
                            "Media": [{"audioCodec": "aac", "Part": [{"key": "/library/parts/266975/moved.m4a"}]}],
                        }]
                    }
                }
                return r
            if endpoint == "/library/parts/266975/moved.m4a":
                raise PlexError("Plex item or playlist not found (404): /library/parts/266975/moved.m4a")
            if endpoint == "/library/metadata/341215":
                r = MagicMock(ok=True, status_code=200)
                r.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [{
                            "ratingKey": "341215",
                            "title": "White Christmas",
                            "grandparentTitle": "Bing Crosby",
                            "Media": [{"audioCodec": "flac", "Part": [{"key": "/library/parts/341215/live.flac"}]}],
                        }]
                    }
                }
                return r
            if endpoint == "/library/parts/341215/live.flac":
                self.assertEqual(kwargs.get("headers", {}).get("Accept"), "*/*")
                self.assertEqual(kwargs.get("headers", {}).get("Range"), "bytes=0-1023")
                return live_stream_resp
            raise AssertionError(f"Unexpected endpoint: {endpoint}")

        self.plex._request = MagicMock(side_effect=fake_request)
        self.plex.search_track = MagicMock(return_value={"id": "341215", "name": "White Christmas", "audio_quality": "FLAC"})

        resp = self.plex.open_track_stream("266975", range_header="bytes=0-1023")
        self.assertIs(resp, live_stream_resp)
        # Octet-stream Content-Type should be upgraded to audio/flac from extension
        self.assertEqual(resp.headers["Content-Type"], "audio/flac")

        # Also test non-browser ALAC triggers Plex universal audio transcode
        transcode_resp = MagicMock(ok=True, status_code=200, headers={"Content-Type": "audio/mpeg"})

        def fake_alac_request(method, endpoint, **kwargs):
            if endpoint == "/library/metadata/888":
                r = MagicMock(ok=True, status_code=200)
                r.json.return_value = {
                    "MediaContainer": {
                        "Metadata": [{
                            "ratingKey": "888",
                            "title": "Lossless Apple",
                            "grandparentTitle": "Artist",
                            "Media": [{"audioCodec": "alac", "Part": [{"key": "/library/parts/888/file.m4a"}]}],
                        }]
                    }
                }
                return r
            if endpoint == "/music/:/transcode/universal/start.mp3":
                return transcode_resp
            raise AssertionError(f"Unexpected ALAC endpoint: {endpoint}")

        self.plex._request = MagicMock(side_effect=fake_alac_request)
        self.plex._is_part_accessible = MagicMock(return_value=True)
        resp_alac = self.plex.open_track_stream("888")
        self.assertIs(resp_alac, transcode_resp)


class TestPlexApiAndTransfers(unittest.TestCase):
    def setUp(self):
        self.api_client = TestClient(app)

    def test_plex_status_and_playlist_crud_endpoints(self):
        with patch.object(plex_client, "is_authenticated", return_value=True), \
             patch.object(plex_client, "list_music_sections", return_value=[{"id": "1", "title": "FLAC Library"}]), \
             patch.object(plex_client, "list_playlists", return_value=[{"id": "501", "name": "Plex Mix", "platform": "plex"}]):
            st = self.api_client.get("/api/plex/status")
            self.assertEqual(st.status_code, 200)
            self.assertTrue(st.json()["authenticated"])
            self.assertEqual(len(st.json()["music_sections"]), 1)

            pls = self.api_client.get("/api/plex/playlists")
            self.assertEqual(pls.status_code, 200)
            self.assertEqual(pls.json()[0]["name"], "Plex Mix")

    @patch.object(client, "is_logged_in", return_value=True)
    @patch.object(plex_client, "is_authenticated", return_value=True)
    def test_universal_transfer_tidal_to_plex_and_plex_to_tidal(self, mock_px_auth, mock_ti_auth):
        mock_ti_pl = {
            "id": "ti_1",
            "name": "TIDAL Mix",
            "tracks": [
                {"index": 0, "id": "t1", "name": "Get Lucky", "artist": "Daft Punk", "isrc": "USQX91300108"},
                {"index": 1, "id": "t2", "name": "Missing Local Song", "artist": "Rare Indie", "isrc": ""},
            ],
        }
        mock_px_pl = {
            "id": "px_1",
            "name": "Plex Mix",
            "tracks": [
                {"index": 0, "id": "9001", "name": "Nightcall", "artist": "Kavinsky"},
            ],
        }

        # 1. TIDAL -> Plex (1 matched in local Plex library, 1 missing)
        with patch.object(client, "get_playlist_details", return_value=mock_ti_pl), \
             patch.object(plex_client, "get_playlist_details", return_value=mock_px_pl), \
             patch.object(plex_client, "search_track", side_effect=[{"id": "9005", "name": "Get Lucky"}, None]), \
             patch.object(plex_client, "add_tracks", return_value=1) as mock_px_add, \
             patch.object(client, "remove_tracks_by_indices", return_value=True) as mock_ti_rem:
            res = self.api_client.post(
                "/api/transfer/universal",
                json={
                    "from_platform": "tidal",
                    "to_platform": "plex",
                    "from_playlist_id": "ti_1",
                    "to_playlist_id": "px_1",
                    "indices": [0, 1],
                    "is_move": True,
                },
            )
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertTrue(data["success"])
            self.assertEqual(data["transferred_count"], 1)
            self.assertEqual(data["unmatched_count"], 1)
            mock_px_add.assert_called_once_with("px_1", ["9005"])
            # Only index 0 (which matched on Plex) should be removed on move!
            mock_ti_rem.assert_called_once_with("ti_1", [0])

        # 2. Plex -> TIDAL
        with patch.object(plex_client, "get_playlist_details", return_value=mock_px_pl), \
             patch.object(client, "get_playlist_details", return_value=mock_ti_pl), \
             patch.object(client, "search_track", return_value={"id": "777888", "name": "Nightcall"}), \
             patch.object(client, "add_tracks", return_value=1) as mock_ti_add:
            res2 = self.api_client.post(
                "/api/transfer/universal",
                json={
                    "from_platform": "plex",
                    "to_platform": "tidal",
                    "from_playlist_id": "px_1",
                    "to_playlist_id": "ti_1",
                    "indices": [0],
                    "is_move": False,
                },
            )
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(res2.json()["transferred_count"], 1)
            mock_ti_add.assert_called_once_with("ti_1", ["777888"])

    @patch.object(plex_client, "is_authenticated", return_value=True)
    def test_import_csv_into_plex(self, mock_px_auth):
        with patch.object(plex_client, "search_track", return_value={"id": "9001", "name": "Get Lucky"}), \
             patch.object(plex_client, "create_playlist", return_value={"id": "px_new", "name": "AI Jazz"}), \
             patch.object(plex_client, "add_tracks", return_value=1) as mock_add:
            res = self.api_client.post(
                "/api/playlists/import",
                json={
                    "title": "AI Jazz",
                    "content": "Title,Artist\nGet Lucky,Daft Punk\n",
                    "platform": "plex",
                },
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["imported_tracks_count"], 1)
            self.assertEqual(res.json()["platform"], "plex")
            mock_add.assert_called_once_with("px_new", ["9001"])


if __name__ == "__main__":
    unittest.main()
