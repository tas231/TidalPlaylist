# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.7.4] - 2026-12-28

### Fixed
- **Plex Audio Playback & Stale Ghost-File Recovery**:
  - **Live File Verification During Matching**: `PlexClient.search_track()` now verifies via a fast LAN `HEAD` probe (`_is_part_accessible`) that the top-ranked candidate's media file actually exists on disk, skipping stale/moved „ghost“ entries left behind when Plex Library Trash hasn't been emptied.
  - **Automatic Playback Fallback for Moved Files**: When playing a track from an existing Plex playlist whose underlying `Part` path returns `404` on disk, `open_track_stream()` automatically resolves and streams a live sibling copy from the Plex library.
  - **Binary Stream Headers, MIME Detection & Universal Transcode Fallback**: Audio and artwork proxy requests now override `Accept: */*` / `image/*`, forward HTTP `Range` / `Accept-Ranges: bytes` headers for seeking, infer accurate audio MIME types (`audio/flac`, `audio/ogg`, `audio/mp4`, `audio/mpeg`), and transparently fall back to Plex's universal audio transcoder (`/music/:/transcode/universal/start.mp3`) for non-browser codecs (`ALAC`, `WMA`, `APE`, `AIFF`, `DSD`, `AC3`, `DTS`).
- **Web UI Audio Preview Player Bar**:
  - Reset duration, current time, and progress bar immediately when switching tracks so previous track durations never linger.
  - Scoped active track playback state by platform (`tidal:ID`, `spotify:ID`, `plex:ID`) and added `error` / `ended` listeners so failed streams cleanly reset Play/Pause state and show an actionable notification.
  - Updated external link label dynamically to **`Open in Plex ↗`**, **`Open in Spotify ↗`**, or **`Open in TIDAL ↗`**.

## [1.7.3] - 2026-12-28

### Fixed
- **Multi-Field Plex Artist, Album Artist, Filename & Year Resolution**:
  - Handled missing/empty `originalTitle` gracefully and prevented `parentTitle` (Album name) from ever being used as a fallback Artist.
  - Evaluated **all** artist fields simultaneously during track matching (`originalTitle`, `grandparentTitle` / Album Artist, and `"01 - Artist - Title.flac"` filename fallback on *Various Artists* / *Soundtrack* compilations when `originalTitle` is empty), so cover albums with ID3 `TOPE` tags and untagged compilation singles both match reliably.
  - Extracted track/album release `year` (`year` / `parentYear`) in Plex track metadata.
- **Thread-Safety, Resource Cleanup & UI Fixes from Code Review**:
  - Replaced shared `requests.Session` with `threading.local()` per-worker HTTP sessions in `PlexClient` for 100% thread-safe TCP Keep-Alive pooling during parallel batch matching.
  - Enabled parallel `search_tracks_batch` during CSV/JSON/M3U imports into Plex.
  - Fixed the `🔀 Merge` modal in the Web UI (which previously read an unpopulated `state.playlists` array).
  - Enabled `+ Panel A` / `+ Panel B` in global `Cmd+K` catalog search to match and add tracks directly into open **Plex** or **Spotify** playlists as well as TIDAL (`/api/{platform}/playlists/{id}/add-matched`).
  - Added proper `upstream.close()` cleanup on Plex audio preview streaming generators and tightened thumbnail path traversal guards.

## [1.7.2] - 2026-12-28

### Added
- **Best Audio Quality Selection & Track Quality Badges**:
  - When matching tracks in **Plex** or **TIDAL** where multiple copies/releases of the same song exist, the matcher now automatically selects the **highest audio quality** file:
    - **Plex**: Lossless (`FLAC` / `ALAC` / `WAV` / `AIFF` / `DSD`, sorted by bitrate) > `Opus` / `AAC` / `OGG Vorbis` > `MP3` (highest kbps wins, e.g. `320k` > `192k` > `128k`).
    - **TIDAL**: `HI_RES_LOSSLESS` (`MAX`) > `LOSSLESS` (`FLAC`) > `HIGH` (`AAC`) > `LOW` — including when multiple releases share the same ISRC.
  - Added compact audio quality badges (`MAX`, `FLAC`, `OGG 192k`, `MP3 320k`, etc.) directly on track rows in the Web UI.
- **Smarter Edition, Accent & Variant Matching**:
  - Strips bracketed and dash-separated edition suffixes (`(Radio Edition)`, `(Radio Edit)`, `(Single Edit)`, `- 2011 Remastered`, `feat. ...`, etc.) and folds Unicode accents/diacritics (`Bublé` ↔ `Buble`, `Céline` ↔ `Celine`, `ß` ↔ `ss`, Unicode hyphens & curly apostrophes).
  - Distinguishes standard studio/remaster/radio-edit versions from special variants (`Live`, `Instrumental`, `Karaoke`, `Acoustic`, `Remix`) so studio tracks prefer studio masters unless a `Live`/`Acoustic` variant was specifically requested.

## [1.7.1] - 2026-12-28

### Fixed
- **Plex Track Search Speed & Accuracy (~10x Faster, Higher Recall)**:
  - Replaced `/hubs/search` (which capped track results at 5 items and failed on combined `Title + Artist` queries) with direct `/library/all?type=10&title=...` queries (up to 60 candidates per title) plus `/search?type=10` fallback and TCP Keep-Alive (`requests.Session`).
  - Added smart punctuation/apostrophe fragment fallback so ASCII apostrophes (`It's`, `Rockin'`) seamlessly match MusicBrainz curly apostrophes (`It’s`, `Rockin’`) in Plex's SQLite database.
  - Added `"The "` artist prefix normalization and `&` / `and` equivalence while preserving strict artist verification against wrong cover versions.
  - Stripped raw HTML tags from Plex `404` / error responses so clean messages are shown.
- **Platform Switch & Reload Race Condition Fix**:
  - Fixed an async race condition where reloading the browser and switching to `🟠 Plex` while a slower TIDAL playlist fetch was still in flight could overwrite the Plex dropdown with TIDAL playlists (and trigger a Plex `404` when selecting a TIDAL UUID).
  - Active platform tabs for Panel A and Panel B are now persisted in `localStorage` across page reloads.
  - Added live spinner & progress state on the Transfer buttons and destination panel during multi-track cross-platform matching, plus static asset cache-busting (`?v=1.7.1`).

## [1.7.0] - 2026-12-28

### Added
- **Plex Media Server / Plexamp Integration (`🟠 Plex` as 3rd Platform)**:
  - **Dual Connection Options (100% Free, No Developer App Needed)**:
    - **Option A — 1-Click Plex OAuth PIN Sign-In**: Approve access in the browser (`app.plex.tv/auth`) and automatically discover local and remote Plex Media Servers (including FritzBox/LAN direct IP fallback).
    - **Option B — Direct Server URL & `X-Plex-Token`**: Connect straight to any local or remote Plex server (e.g. `http://192.168.1.50:32400`) even offline on a home LAN.
  - **Server & Music Library Switcher**: Switch between multiple discovered Plex servers or target a specific Plex Music Library section for track matching.
  - **Full Plex Audio Playlist Management**:
    - Browse all Plex/Plexamp audio playlists (`[ 🎵 TIDAL | 🟢 Spotify | 🟠 Plex ]` tabs in Panel A & Panel B).
    - Create, rename/edit descriptions, delete, drag & drop reorder (`⋮⋮`), sort & permanently save order, shuffle, auto-split (>99 tracks), selective duplicate cleaner, and remove locally available tracks.
    - Handles compilation / *Various Artists* albums accurately via `originalTitle`.
    - Secure local artwork proxy (`/api/plex/thumb`) and direct audio preview streaming (`/api/plex/stream/{track_id}`) without exposing `X-Plex-Token` in browser URLs.
  - **3-Way Cross-Platform Transfers (`TIDAL ↔ Spotify ↔ Plex`)**:
    - Transfer Plex playlists to TIDAL or Spotify via catalog matching.
    - Transfer TIDAL or Spotify playlists into your local Plex Media Server library with strict normalized Title + Artist matching and an unmatched report for tracks missing on disk.
  - **Multi-Platform Export & Import**:
    - Export any TIDAL, Spotify, or Plex playlist to **CSV**, **JSON**, or **M3U8**.
    - Import CSV (including AI-generated `Title,Artist` lists!), JSON, or M3U8 directly into **TIDAL, Plex, or Spotify**.

## [1.6.0] - 2026-12-01

### Added
- **Public / Private Playlist Visibility & Share Links (TIDAL & Spotify)**:
  - **1-Click Visibility Toggle Badge**: Added an interactive `🌐 Public` / `🔒 Private` badge directly in the playlist header of Panel A and Panel B to toggle playlist visibility in a single click.
  - **1-Click Share Link Button (`🔗`)**: Added a share button next to the playlist edit/delete actions to copy the direct TIDAL or Spotify share URL to the clipboard (with a helpful reminder if the playlist is still private).
  - **Create & Edit Playlist Modals**: Added `🌐 Public playlist` checkboxes when creating a new playlist or editing an existing playlist's title & description.
  - **REST API**: Added `PUT / POST /api/{platform}/playlists/{playlist_id}/visibility` (plus legacy `/api/playlists/{playlist_id}/visibility`) and `public` field support on `POST` and `PUT / PATCH` playlist endpoints.
  - **CLI Support**:
    - Added `visibility <playlist> --public | --private` subcommand.
    - Added `--public` flag to `create` and `--public` / `--private` flags to `rename`.
    - Added `Visibility` column (`Public` / `Private`) to `list` table output.

## [1.5.2] - 2026-11-14

### Added
- **Flexible CSV / Text Import with Title & Artist Catalog Matching**:
  - CSV files now only require **Title & Artist** (e.g. `Titel` & `Interpret` or `Title` & `Artist`) to import playlists.
  - All other fields (Album, Duration, Track#, Genre, Index) are 100% optional and ignored during catalog matching.
  - **Mandatory vs. Optional Fields Guide**:
    - **Mandatory (Choose one identification path)**:
      1. `Title` + `Artist` (German: `Titel` + `Interpret`, `Künstler`, `Band` / English: `Title` + `Artist`, `Track`, `Song`)
      2. `ISRC` code
      3. Direct numeric `tidal_id` / `id` (instant fast path from backup exports)
    - **Optional (Kann-Felder)**: `Album`, `Duration` / `Dauer`, `Track #`, `Index`, `Genre`.
  - Automatically searches the TIDAL catalog for each row if direct track IDs are not provided.
  - Direct backup imports containing TIDAL IDs continue to use the instant fast path without catalog searches.
  - Full support for German column headers (`Titel`, `Interpret`, `Künstler`, `Band`, `Lied`, etc.) and English headers (`Title`, `Artist`, `Track`, `Song`).
  - Automatic delimiter detection for comma (`,`), semicolon (`;` as used in German Excel), and tab (`\t`).
  - Support for headerless 2-column CSVs (`Title, Artist` or `Artist, Title`) and 1-column `Artist - Title` lists.
  - Support for ISRC codes in CSV/JSON.
  - Enhanced M3U/M3U8 import to resolve `#EXTINF` metadata via catalog search.
  - Added unmatched track count and warning feedback in the Web UI and CLI.
  - Added helpful format guidance note directly in the Import modal.

## [1.5.1] - 2026-11-14

### Added
- **Allow Selecting Original Track for Deletion**:
  - The first/original track occurrence in each duplicate group now features an interactive checkbox just like duplicates.
  - Defaults to unchecked (`✓ Keeping (Original)`), but can be checked directly by the user to mark the original for deletion (`🗑 Remove (Original)`).
  - Clicking "Keep this instead" on any duplicate now instantly marks the original for deletion and keeps that duplicate.
  - Added warning badge `⚠️ All copies will be removed` if every track in a duplicate group is selected for deletion.

## [1.5.0] - 2026-11-14

### Added
- **Selective Duplicates Removal with Checkboxes & Version Swapping**:
  - The Duplicates Cleaner modal now presents interactive tick marks (checkboxes) before each detected duplicate track.
  - By default, all duplicate copies are selected for removal and the original is marked `Original (Kept)`.
  - Users can uncheck any duplicate version they want to keep in the playlist (e.g., remasters, acoustic, live, or alternate versions).
  - Added dynamic status badges: `🗑 Remove` (red when selected for deletion) and `✓ Keeping` (green when unselected).
  - Added a "Keep this instead" button on every duplicate row to easily swap which copy is treated as original and preserved.
  - Added `Select All` and `Deselect All` bulk actions to the duplicates toolbar.
  - Backend API (`POST /api/playlists/{playlist_id}/duplicates/clean` and `/api/{platform}/playlists/{playlist_id}/duplicates/clean`) updated to accept specific `indices` payload while preserving CLI full-clean fallback.
  - Added duplicate detection and selective cleaning support for Spotify playlists.

## [1.4.4] - 2026-11-14

### Added
- **Native OS Folder Picker Dialog ("Browse...") for Remove Locally Available**:
  - Added a `📁 Browse...` button directly next to the local directory input in the *Remove Locally Available* modal.
  - Automatically launches the native OS directory selection window:
    - **macOS**: Native Finder folder chooser via AppleScript (`osascript`).
    - **Windows**: Native Windows Explorer FolderBrowserDialog via PowerShell.
    - **Linux**: Native Zenity or KDialog folder selector.
    - Universal Tkinter fallback if external dialogs are unavailable.
  - Automatically fills in the full absolute path and immediately kicks off folder scanning and track matching seamlessly.
  - Added backend endpoint `POST /api/utils/browse-folder` and comprehensive unit test coverage.

## [1.4.3] - 2026-11-14

### Fixed
- **TIDAL to TIDAL In-Platform Transfer**:
  - Fixed parameter keyword arguments (`from_playlist_id` and `to_playlist_id`) in `/api/transfer/universal` that caused an unhandled error when copying or moving tracks between two TIDAL playlists.
  - Added full test coverage for in-platform transfers (`tidal_to_tidal_copy` and `tidal_to_tidal_move`).
  - Added resilient error decoding in frontend `api()` to cleanly display backend error messages instead of JSON parse token errors.

### Improved
- **Header Line Elegance & Spacing**:
  - Redesigned the top navigation bar into sleek, logically grouped zones with generous whitespace:
    - Left: Logo + compact search trigger bar (`⌘K`).
    - Center/Right: Connected accounts group (`TIDAL` badge with max-width username truncation and tooltip, `Spotify` badge).
    - Right: Action tools (`Merge`, `Import`, `+ New Playlist`, `Guide` icon, `Refresh` icon).
  - Eliminates header line crowding on laptop and split-screen desktop displays.

## [1.4.2] - 2026-11-14

### Added
- **Multi-Selection Delete Button (`🗑 Remove (N)`)**:
  - Added a dedicated delete trash bin button directly in each panel's selection toolbar right next to the selected count (e.g. `4 selected`).
  - Automatically appears whenever one or multiple tracks are selected in Panel A or Panel B.
  - Allows deleting multiple selected tracks directly from within the active playlist panel without needing to use the center transfer dock.

## [1.4.1] - 2026-11-13

### Fixed & Improved
- **Playlist Header Menu Layout & Wrapping**:
  - Restructured the playlist meta card into clean, multi-row layout:
    - Row 1: Playlist Title with rename (`✎`) and delete (`🗑`) buttons pinned at top-right.
    - Row 2: Playlist description.
    - Row 3: Stats badges (track count, duration, duplicate count).
    - Row 4: Dedicated action pill buttons toolbar (`Split`, `Duplicates`, `Remove Local`, `Shuffle`, `Export`) with `flex-wrap: wrap;`.
  - Fixes action buttons being cut off or hidden on split screens and restores visibility of playlist title and delete playlist button.
- **Track Row Delete Button (`🗑`)**:
  - Added a dedicated delete trash bin button directly on each individual track row.
  - Allows 1-click removal of any song directly from the playlist with safety confirmation dialog, without needing to select checkboxes and navigate to the center dock.

## [1.4.0] - 2026-11-13

### Added
- **Remove Locally Available Tracks (`📂 Remove Local`)**:
  - Recursively scans any local music directory (supporting `.mp3`, `.flac`, `.m4a`, `.aac`, `.alac`, `.wav`, `.aiff`, `.ogg`, `.opus`, `.wma`).
  - High-precision matching engine with 3-tier intelligence:
    1. **ISRC Match**: Exact 1:1 match if audio tags contain ISRC metadata.
    2. **Normalized Title + Artist Match**: Strips diacritics, punctuation, and common release noise patterns (`(2011 Remaster)`, `[feat. X]`, `- Live`).
    3. **Fuzzy / Directory Artist Match**: Discovers files where artist is in the directory path or partially formatted in filename.
  - Interactive **Remove Local Modal** in Web UI for both TIDAL and Spotify playlists:
    - Path input with quick suggestion pills (`~/Music`, `~/Downloads`).
    - Recursive scanning progress indicator and tag analysis.
    - Checkbox results list showing matched track titles, match type, and local file paths.
    - Select all / deselect all controls and safe confirmation dialog.
  - New CLI command: `tidal-manager remove-local <playlist> <directory> [--dry-run] [--yes]`.
  - Backend API endpoints: `POST /api/{platform}/playlists/{id}/match-local` and `POST /api/{platform}/playlists/{id}/remove-local` (plus backward-compatible legacy routes).

## [1.3.1] - 2026-11-13

### Fixed
- **Spotify Status Error Handling**: Resolved server logger reference issue in `/api/spotify/status`.
- **Spotify Developer Policy Guidance**: Added explicit detection and UI warnings for Spotify's policy requiring an active Spotify Premium subscription for the Developer App owner.

## [1.3.0] - 2026-11-13

### Added
- **Dual-Platform TIDAL & Spotify Support**:
  - Independent service switcher tabs `[ 🎵 TIDAL ]` `[ 🟢 Spotify ]` for both **Panel A** and **Panel B**.
  - Manage in-platform playlists (TIDAL ↔ TIDAL, Spotify ↔ Spotify) and cross-platform playlists seamlessly.
- **Bi-Directional Cross-Platform Transfers**:
  - Transfer songs from **TIDAL → Spotify** and from **Spotify → TIDAL**.
  - Supports both **Copy** and **Move** operations via UI transfer dock buttons and drag-and-drop.
- **Smart Catalog Matching (ISRC + Title/Artist)**:
  - High-precision track lookup utilizing international standard **ISRC** (International Standard Recording Code) for exact 1:1 cross-platform track matching.
  - Automatic fallback to normalized Title + Artist search when ISRC is unavailable.
  - Comprehensive **Transfer Report Modal** highlighting successful transfers and listing any unmatched tracks.
- **Native Spotify OAuth2 Integration**:
  - Secure authorization code flow with local PKCE/secret support, automatic token refresh, and persistent session management.
  - One-click Spotify connection modal with step-by-step developer setup instructions and OAuth popup approval.
  - Account badge with Spotify username display and disconnect option.
- **Universal Transfer & Platform-Agnostic Backend Routes**:
  - `POST /api/transfer/universal` supporting all 4 transfer permutations.
  - Clean platform routes: `/api/{platform}/playlists`, `/reorder`, `/tracks`, etc.
  - Symmetrical `search_track` implemented on both `TidalClient` and `SpotifyClient`.
- **Automated Test Suite**:
  - Added full test suites for Spotify OAuth, playlist CRUD, and universal cross-platform transfers (`tests/test_spotify.py`, `tests/test_transfer.py`).
- **Official PyPI Release**:
  - Published to PyPI as [`tidal-playlist-manager`](https://pypi.org/project/tidal-playlist-manager/).
  - Direct installation via `pip install tidal-playlist-manager` and execution with `tidal-manager` console script.
  - Automated CI/CD publishing via PyPI Trusted Publishing (OIDC).
- **Multi-Platform Standalone Binaries**:
  - Automated GitHub Actions release pipeline building self-contained executables for **Windows** (`.exe`), **macOS**, and **Linux** (`.tar.gz`) without requiring a local Python installation.

## [1.2.2] - 2026-11-11

### Added
- **Windows & Linux Support**:
  - Added native Windows launcher `run.bat` for one-click setup and execution on Windows.
  - Added `requirements.txt` for standard dependency installation across all environments.
  - Documented setup and prerequisites for macOS, Windows, and Linux in `README.md`.
- **Explicit Liability & Testing Disclaimers**:
  - Added dedicated limitation of liability section in `README.md` and user-facing testing notices in the Web UI login screen and in-app Guide modal stating the software is provided "as is" for testing and evaluation purposes without warranty.
- **Project Status & Forking Notice**: Clarified that active ongoing feature development is not planned and invited users to freely fork and adapt the code under the MIT License.

### Changed
- **Full Internationalization (English)**:
  - Standardized all application text, in-app user guide modal, UI hints, tooltips, and documentation into fluent English for international users.

## [1.2.1] - 2026-11-11

### Added
- **In-App User Guide Modal**: Added an interactive "Guide" button in the header bar and an illustrated Quickstart / Feature walkthrough modal explaining drag-and-drop, sorting, duplicates, backup/export/import, split, and search.
- **Enhanced Transfer Hints**: Updated transfer dock hints to highlight both in-playlist reordering via `⋮⋮` handles and cross-panel transfers.
- **Modal Backdrop Dismiss**: Clicking outside any modal dialog on the darkened overlay now gracefully closes the dialog.

### Documentation
- **Comprehensive README.md**: Added detailed feature descriptions, an organized Web UI walkthrough table, keyboard shortcuts reference, and complete CLI command table.

### Security
- **Hardened Repository Ignored Patterns**: Extended `.gitignore` with strict exclusion filters for session files, OAuth tokens, `.env` variants, private keys (`.pem`, `.key`), certificates, credentials, and secrets to ensure zero sensitive data or credentials can ever be tracked or committed.

## [1.2.0] - 2026-11-11

### Added
- **In-Playlist Drag & Drop Reordering**:
  - Drag tracks up or down within the same playlist to instantly reorder their playback position.
  - Interactive visual drop indicators (`drop-before` / `drop-after` cyan border lines) and drag grip handle (`⋮⋮`).
  - Optimistic UI reordering for instant visual feedback, synchronized with TIDAL cloud via `POST /api/playlists/{id}/reorder`.

## [1.1.2] - 2026-11-11

### Added
- **Flexible Import Destination**: The Import modal now lets users choose their destination target:
  - ✨ Create as a brand new playlist on TIDAL (with custom or detected title)
  - 📥 Append imported tracks directly to the currently selected playlist in **Panel A**
  - 📥 Append imported tracks directly to the currently selected playlist in **Panel B**
- Automatically disables panel options when no playlist is loaded in that panel and reloads the respective panel upon completion.

## [1.1.1] - 2026-11-11

### Fixed
- **Title Sorting**: Fixed property name mapping (`title` -> `name`) in client-side sort algorithm so sorting by Title (A-Z) operates correctly. Added `localeCompare` for international/accented titles.
- **Dynamic Row Indexing**: When sorted, row numbering reflects the current sorted positions (1, 2, 3...) instead of raw playlist indices.
- **Server Auto-Reload**: Configured uvicorn with `reload=True` to prevent stale Python server processes after updates.
- **Duplicates Endpoint**: Resolved 404 error caused by stale server instance running prior to endpoint addition.

## [1.1.0] - 2026-11-11

### Added
- **🔍 Duplicate Finder & Cleaner**:
  - Automatic detection of duplicate tracks by exact TIDAL Media ID and normalized Title + Artist.
  - Duplicates inspection modal with grouped copies and 1-click duplicate removal (keeping earliest added).
  - CLI command: `tidal-manager duplicates <playlist> [--clean]`.
- **💾 Backup & Export / Import**:
  - Export playlists directly to **JSON** (full metadata), **CSV** (spreadsheet format), or **M3U8** (media players / DJ gear).
  - Import playlists from JSON, CSV, or M3U files (auto-detected) with automatic track resolution.
  - CLI commands: `tidal-manager export <playlist>` and `tidal-manager import <file>`.
- **🔀 Playlist Merge & Cloud Shuffle**:
  - Merge multiple playlists into a new unified playlist with optional automatic deduplication.
  - True cloud shuffle: randomize playlist track ordering permanently on TIDAL.
  - CLI commands: `tidal-manager merge` and `tidal-manager shuffle <playlist>`.
- **📊 Sorting & Ordering**:
  - Sort tracks by Title, Artist, Album, or Duration in ascending or descending order.
  - One-click "Save Order" to commit sorted order permanently to TIDAL.
- **🎧 30-Second Audio Preview**:
  - Play preview button directly on album artwork of every track.
  - Sticky bottom mini audio player bar with scrub slider, duration display, and 1-click fallback to the TIDAL web player.
- **🖱️ Drag & Drop**:
  - Interactive HTML5 Drag & Drop: drag tracks directly from Panel A into Panel B (and vice versa) to copy or move.
- **🔎 Integrated TIDAL Catalog Search**:
  - Search full TIDAL catalog across all tracks, artists, and albums (shortcut: `Cmd+K` / `Ctrl+K`).
  - Direct "+ Add to Panel A" / "+ Add to Panel B" buttons on search results.
  - CLI command: `tidal-manager search <query>`.
- **Open Source & Licensing**:
  - Added MIT License ([`LICENSE`](LICENSE)) and made the repository public on GitHub.

---

## [1.0.0] - 2026-11-11

### Added
- **Initial Release of TIDAL Playlist Manager**:
  - Dual-pane side-by-side Web UI for visual playlist comparison and transfer.
  - Read user playlists with album art, track counts, explicit tags, and formatted durations.
  - Create, rename, and delete personal playlists.
  - Copy tracks between playlists with multi-selection and live search filter.
  - Move tracks between playlists (atomic append to destination and removal from source).
  - **⚡ Auto-Split (>99 Tracks)**: Automatically split large playlists into chunks of max 99 tracks with numerical suffixes (`[Name] 1`, `[Name] 2`, `[Name] 3`...).
  - Secure TIDAL OAuth2 Device Code authorization flow (`link.tidal.com`) with persistent token storage and auto-refresh.
  - Comprehensive Command-Line Interface (`cli.py` / `main.py`).
  - macOS double-clickable launchers: `Start.command` and `Tidal Playlist Manager.app`.
  - Comprehensive automated test suite with unit and API integration tests.
