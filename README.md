# TIDAL, Spotify & Plex Playlist Manager 🎵🟢🟠

[![PyPI version](https://img.shields.io/pypi/v/tidal-playlist-manager.svg?color=blue)](https://pypi.org/project/tidal-playlist-manager/)
[![Release](https://img.shields.io/github/v/release/tas231/TidalPlaylist?color=cyan&label=release)](https://github.com/tas231/TidalPlaylist/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.9+](https://img.shields.io/badge/python-3.9+-3776AB.svg?logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Platform: macOS | Linux | Windows](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey.svg)](https://github.com/tas231/TidalPlaylist)

**Your all-in-one, free desktop control center for TIDAL, Spotify, and Plex / Plexamp playlists — with a sleek Dual-Pane Web UI and full Command-Line Interface (CLI).**

Organize playlists side-by-side, transfer songs across all directions (**TIDAL ↔ Spotify ↔ Plex**) with smart **ISRC & local library matching**, **export & back up** your library to **CSV, JSON, or M3U8**, and **import** any tracklist or spreadsheet (even with just *Title & Artist*). Runs 100% locally on **Windows, macOS, and Linux** — no subscriptions, no track limits, and ready to launch as a standalone app without installing Python.

---

## 🎯 What You Get at a Glance

| Capability | What It Does for You |
|---|---|
| 🖥️ **Side-by-Side Dual-Pane UI** | Open any two playlists next to each other across **🎵 TIDAL**, **🟢 Spotify**, and **🟠 Plex / Plexamp** to compare, drag & drop, copy, or move songs. |
| 🔄 **3-Way Cross-Platform Transfers** | Move or copy playlists freely between **TIDAL ↔ Spotify ↔ Plex** using exact **ISRC** matching for streaming catalogs and strict *Title + Artist* matching for your local Plex music library. |
| 💾 **Export, Backup & Flexible Import** | **Export** playlists to **CSV** (Excel/DJ tools), **JSON** (full backup), or **M3U8** (VLC/media players). **Import** backups or simple `Title, Artist` spreadsheets into a new or existing playlist. |
| 🤖 **AI-Generated Playlists** | Ask **any AI** (Gemini, ChatGPT, Claude) to curate a playlist of your liking as a simple `Title,Artist` CSV — paste or upload it to create a playable playlist in seconds! |
| 🔍 **Smart Duplicate Cleaner** | Finds duplicate tracks and different releases of the same song — with interactive checkboxes so **you** decide which version (or original) to keep or remove. |
| ⚡ **Auto-Split (> 99 Tracks)** | Splits oversized playlists into clean 99-track parts (`Playlist 1`, `Playlist 2`, …) for car infotainment systems, CarPlay, and HiFi streamers with 100-track limits. |
| 📂 **Remove Locally Owned Songs** | Scans your local music folder (`.flac`, `.mp3`, `.m4a`, `.wav`) and removes songs from your streaming playlist that you already own on disk. |
| 🔐 **100% Local & Private** | Authenticates directly via official OAuth. Your credentials and playlists never pass through third-party servers. |

> [!IMPORTANT]
> ### ⚠️ SPOTIFY PREMIUM REQUIREMENT (SPOTIFY DEVELOPER POLICY)
> **SPOTIFY STRICTLY REQUIRES AN ACTIVE SPOTIFY PREMIUM SUBSCRIPTION FOR THE ACCOUNT THAT OWNS THE DEVELOPER APP.**  
> Spotify Free accounts are blocked server-side by Spotify's Web API with:  
> `403 Forbidden: Active premium subscription required for the owner of the app`.  
> *TIDAL works out-of-the-box with any TIDAL account. If you also want to connect Spotify, please ensure your Spotify Developer App is created using an account with an active Spotify Premium subscription (Individual, Duo, or Family).*

---

## ✨ Detailed Features

- 🔄 **Multi-Platform & Cross-Platform Transfers (TIDAL, Spotify & Plex)**:
  - Independently switch **Panel A** and **Panel B** between **🎵 TIDAL**, **🟢 Spotify**, and **🟠 Plex Media Server / Plexamp**.
  - **Same-service & cross-service**: Copy or move tracks within any service or directly across **TIDAL ↔ Spotify ↔ Plex**.
  - **Smart ISRC & Local Library Matching**: Matches streaming tracks via their 12-character ISRC (International Standard Recording Code), and matches against your local Plex music library via strict normalized *Title + Artist* verification (including *Various Artists* compilation support).
  - **Detailed Transfer Report**: Shows a clear summary of transferred songs and lists any tracks unavailable on the target service or missing from your local Plex library.
- 💾 **Backup, Export & Smart Playlist Import**:
  - **1-Click Export**: Download any playlist as **CSV** (ideal for Excel, Numbers, or DJ software), **JSON** (complete metadata backup), or **M3U8** (for VLC and media players).
  - **Flexible Import Destinations**: Import files into a **brand-new playlist**, or **append** tracks directly into the open playlist in **Panel A** or **Panel B**.
  - **Forgiving CSV / Text Import**: You don't need internal track IDs — a simple table with **Title & Artist** (English or German headers like `Titel;Interpret`), an **ISRC** column, or a plain `Artist - Title` text list is automatically matched against the TIDAL catalog!
- 🖱️ **Intuitive Drag & Drop & Track Management**:
  - **Side-by-Side Inspection**: Browse tracklists with album artwork, explicit badges, track lengths, total playlist duration, and instant text filtering.
  - **In-Playlist Reordering**: Grab any song by its grip handle (`⋮⋮`) to drag it up or down and save the new sequence directly to the cloud.
  - **Cross-Panel Drag & Drop**: Drag selected songs from Panel A into Panel B (or vice versa) to copy them — or hold <kbd>Alt</kbd> / <kbd>Shift</kbd> while dragging to move them.
  - **Public / Private & Sharing**: Toggle any personal playlist between `🔒 Private` and `🌐 Public` in one click, and copy direct share links via `🔗`.
- 🔍 **Interactive Duplicate Finder & Version Selector**:
  - Detects both exact duplicate IDs and duplicate recordings (e.g., standard vs. remastered or deluxe editions) via normalized *Title + Artist* matching.
  - Interactive checkboxes let you uncheck versions you want to keep, select originals for deletion, or click **"Keep this instead"** to swap versions effortlessly.
- 📂 **Remove Locally Available Tracks**:
  - Pick any local music folder via the native OS folder dialog (`📁 Browse...`) to recursively scan `.mp3`, `.flac`, `.m4a`, `.wav`, and more.
  - Matches local files against your streaming playlist by ISRC tags, ID3/FLAC metadata, and filenames, letting you review and remove already-owned songs in one click.
- ⚡ **Auto-Split Large Playlists (> 99 Tracks)**:
  - Automatically divides playlists exceeding 99 songs into numbered 99-track parts (`[Name] 1`, `[Name] 2`, `[Name] 3`, …) while preserving track order.
- 🔀 **Merge, Cloud Shuffle & Custom Sorting**:
  - **Merge**: Combine multiple playlists into one master collection (with optional automatic deduplication).
  - **Sort & Save Order**: Sort playlists by *Title*, *Artist*, *Album*, or *Duration* (ascending/descending) and click **Save Order** to make it permanent in the cloud.
  - **Cloud Shuffle**: Permanently randomize a playlist's track order in one click.
- 🎧 **Built-In Audio Preview & Global Catalog Search**:
  - Click any track's cover art for an instant **30-second audio preview** in the bottom player bar.
  - Press <kbd>Cmd+K</kbd> / <kbd>Ctrl+K</kbd> anywhere to search the catalog and add songs straight to Panel A or Panel B.

---

## 🚀 Installation & Launch Options

Choose whichever method is easiest for you:

### 📦 Option 1: Standalone Desktop App (No Python Required)
If you don't have Python installed and want a simple 1-click experience:
1. Head over to the **[Latest Releases](https://github.com/tas231/TidalPlaylist/releases)** page on GitHub.
2. Download the pre-built archive for your operating system:
   - **Windows**: `TidalPlaylistManager-Windows-x64.zip` (extract and double-click `TidalPlaylistManager.exe`)
   - **macOS**: `TidalPlaylistManager-macOS.zip` (extract and open `TidalPlaylistManager`)
   - **Linux**: `TidalPlaylistManager-Linux-x64.tar.gz`
3. The app starts locally and immediately opens the Web UI in your default browser!

---

### 🐍 Option 2: Install via pip / pipx (PyPI)
If you have Python 3.9+ installed:

#### Installation
```bash
# Recommended: Install in an isolated environment with pipx:
pipx install tidal-playlist-manager

# Or install in your active Python environment:
pip install tidal-playlist-manager
```

#### Launch
Start the app anytime from any terminal:
```bash
tidal-manager
```

#### How to update to the latest version:
To update your installation to the latest release on PyPI:
```bash
# For pipx users (bypasses local cache to fetch the newest release immediately):
pipx upgrade --pip-args="--no-cache-dir" tidal-playlist-manager

# For standard pip users:
pip install --upgrade --no-cache-dir tidal-playlist-manager
```

---

### 💻 Option 3: Run from Git Source Checkout

#### Prerequisites
- **Python 3.9 or higher** ([python.org](https://www.python.org/downloads/)).
  - *Windows users:* Make sure to check **"Add Python to PATH"** during setup.
  - *Linux users (Ubuntu/Debian):* `sudo apt install python3 python3-venv python3-pip`.

#### Launching from source:
- **🍎 macOS**: Double-click `Start.command` or `Tidal Playlist Manager.app` (or `./run.sh` in Terminal).
- **🪟 Windows**: Double-click `run.bat` in File Explorer.
- **🐧 Linux**: Run `chmod +x run.sh && ./run.sh` in Terminal.

---

### 🔑 Connect your Accounts

#### 1. TIDAL (Primary)
1. Once started, your default browser opens at **`http://127.0.0.1:8000`**.
2. Click **Connect with TIDAL**.
3. Click the authorization link to approve the code in your browser (no password required).
4. Once approved, the manager will instantly load your TIDAL playlists!

#### 2. Spotify (Optional for Dual-Platform & Transfers)

> [!WARNING]
> ### 🚨 CRITICAL SPOTIFY REQUIREMENT (MUST READ BEFORE CONNECTING):
> **SPOTIFY STRICTLY REQUIRES AN ACTIVE SPOTIFY PREMIUM SUBSCRIPTION FOR THE ACCOUNT USED TO CREATE THE DEVELOPER APP.**  
> 
> Due to Spotify's developer API policy changes, **Spotify Free accounts are blocked by Spotify's API** and will fail with `403 Forbidden: Active premium subscription required for the owner of the app`.  
> 
> 👉 **YOU MUST LOG INTO [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) WITH AN ACCOUNT THAT HAS AN ACTIVE SPOTIFY PREMIUM PLAN (Individual, Duo, or Family) TO CREATE YOUR APP!**

1. In the top-right header, click **🟢 Connect Spotify** (or select the **🟢 Spotify** tab on Panel A or Panel B).
2. Enter your Spotify Developer App credentials:
   - Go to [Spotify Developer Dashboard](https://developer.spotify.com/dashboard) (logged into your **Spotify Premium** account).
   - Click **Create app** (App name: *TidalPlaylist*, Redirect URI: `http://127.0.0.1:8000/api/spotify/callback`).
   - Copy and paste your **Client ID** and **Client Secret**.
3. Click **Save & Authorize Spotify**. A popup window will prompt you to approve access.
4. Once connected, your Spotify account badge appears and you can select Spotify in either panel!

#### 3. Plex Media Server / Plexamp (Optional — 100% Free & Local)
1. Click **🟠 Plex** in the top header (or select the **🟠 Plex** tab on Panel A or Panel B).
2. Connect using whichever method you prefer:
   - **Option A — 1-Click Sign In with Plex (Recommended)**: Click **🟠 Sign in with Plex (Browser)**, approve in your browser just like Plexamp, and your local/remote Plex Media Server is detected automatically!
   - **Option B — Direct Server URL & Token**: Enter your Plex server address (e.g. `http://192.168.1.50:32400`) and `X-Plex-Token` to connect directly over your home LAN.
3. *(Optional)* Click **`Plex ⚙`** in the header anytime to switch between multiple Plex servers or pick a specific Music Library section for track matching.

---

## 📖 User Guide (Web UI Walkthrough)

| Feature | How to Use |
|---|---|
| **Platform Switcher** | Use the `[ 🎵 TIDAL ]`, `[ 🟢 Spotify ]`, and `[ 🟠 Plex ]` tabs at the top of Panel A and Panel B to choose the service for each side independently. |
| **Dual-Pane View** | Select a playlist in Dropdown A and Dropdown B to inspect and manage two playlists side-by-side. |
| **Public / Private & Share Link** | Click the `🔒 Private` / `🌐 Public` badge in the playlist header to toggle visibility in 1 click (or set it when creating/editing a playlist). Click `🔗` to copy the direct share URL! |
| **Cross-Platform Transfer** | Set Panel A to TIDAL and Panel B to Spotify (or vice-versa). Select songs and click `Copy →` or `Move →` (or drag & drop). Matches via ISRC standard with Title/Artist fallback and shows a detailed transfer report. |
| **In-Playlist Reordering (Drag & Drop)** | Grab any song by the grip handle (`⋮⋮`) on the left and drag it up or down. A cyan indicator line shows the drop position. The new order is saved directly to your cloud playlist. |
| **Copy / Move Tracks** | Select tracks using checkboxes and click `Copy →` or `Move →`, or drag & drop songs directly between panels (hold <kbd>Alt</kbd> or <kbd>Shift</kbd> to move). |
| **Sort & Save Order** | Select a sort criteria like `Title (A-Z)` in the panel header. Click `Save Order` to commit this order permanently to your cloud playlist. |
| **Clean Duplicates** | Click `🔍 Duplicates` in the playlist header. Review grouped duplicate copies, use checkboxes (or `Keep this instead`) to choose which version/original to keep, and remove selected duplicates in 1 click. |
| **Remove Locally Available** | Click `📂 Remove Local` in the playlist header. Click `📁 Browse...` (or enter a folder like `~/Music`), scan for matching local audio files, and remove songs you already own on disk. |
| **Backup & Export** | Click `💾 Export`, choose **CSV** (Excel), **JSON** (full metadata), or **M3U8** (media players), and download your playlist backup. |
| **Import** | Click `Import` in the top bar to create a playlist or append to Panel A/B. **Mandatory fields**: Only `Title` & `Artist` (or `Titel` & `Interpret` / `ISRC` / `TIDAL-ID`) are required; all other columns (Album, Duration, etc.) are optional. Supports CSV, TSV, JSON, and M3U. |
| **Split Large Playlists** | Click `⚡ Split (>99)` to divide playlists with > 99 tracks into clean 99-track chunks (`... 1`, `... 2`). |
| **Catalog Search & Preview** | Press `Cmd+K` to search millions of tracks. Click any track cover artwork for an instant 30-second audio preview. |

---

### 📥 Playlist Import Guide: Mandatory vs. Optional Fields

When importing playlists from spreadsheets, text files, or other music services, **only Title and Artist are required**:

| Field / Column | Status | Supported Headers (Case-Insensitive) | Description |
|---|---|---|---|
| **Title** | **Mandatory\*** | `Title`, `Titel`, `Track`, `Track Name`, `Song`, `Lied`, `Name` | Name of the song |
| **Artist** | **Mandatory\*** | `Artist`, `Interpret`, `Künstler`, `Band`, `Performer` | Name of the artist or band |
| **ISRC** | **Alternative\*** | `ISRC`, `ISRC-Code`, `isrc` | 12-character international track code |
| **TIDAL ID** | **Alternative\*** | `tidal_id`, `track_id`, `id` | Direct TIDAL ID (fast-path from backup exports) |
| **Album** | *Optional* | `Album`, `Album Name`, `Platte` | Informational only (safely ignored) |
| **Duration** | *Optional* | `Duration`, `Dauer`, `Time`, `Length` | Informational only (safely ignored) |
| **Track / Index** | *Optional* | `Index`, `Track #`, `Tracknr`, `Nr` | Informational only (safely ignored) |
| **Genre / Year** | *Optional* | `Genre`, `Year`, `Jahr` | Informational only (safely ignored) |

*\*Only **one** identification path is required: either (Title + Artist), or an ISRC code, or a direct TIDAL track ID.*

#### Supported File Types & Examples

1. **Standard Comma CSV (`Title,Artist`)**:
   ```csv
   Title,Artist
   Blinding Lights,The Weeknd
   Bohemian Rhapsody,Queen
   ```

2. **German Excel CSV with Semicolon (`;`) & Optional Columns**:
   ```csv
   Titel;Interpret;Album;Dauer
   Summer in the City;The Lovin' Spoonful;Hums of the Lovin' Spoonful;2:40
   Hotel California;Eagles;Hotel California;6:30
   ```

3. **Headerless 2-Column Text List**:
   ```csv
   Starboy, The Weeknd
   Like a Prayer, Madonna
   ```

4. **Single-Column `Artist - Title` List**:
   ```text
   Daft Punk - Get Lucky
   Kavinsky - Nightcall
   ```

5. **M3U / M3U8 Playlist**:
   ```text
   #EXTM3U
   #EXTINF:210,Daft Punk - Get Lucky
   music.mp3
   ```

#### 🤖 Bonus Tip: Generate Custom Playlists with Any AI (Gemini, ChatGPT, Claude)

Because the importer only requires **`Title,Artist`** and lets you paste raw text directly (no file saving required!), you can turn **any AI assistant** into your personal DJ:

1. **Ask your favorite AI** using a prompt like this:
   ```text
   Create a 25-song playlist for a relaxed Sunday morning jazz & soul brunch
   (or: 80s synth-pop road trip / 130 BPM running workout / acoustic rainy-day indie).
   Output ONLY raw CSV text with the header Title,Artist and wrap any titles containing commas in quotes.
   ```
2. **Copy the AI's CSV output**, for example:
   ```csv
   Title,Artist
   Sunday Morning,Maroon 5
   Come Away With Me,Norah Jones
   Lovely Day,Bill Withers
   Put Your Records On,Corinne Bailey Rae
   Easy,Commodores
   ```
3. **Import in 1 Click**:
   - In the Playlist Manager top bar, click **`📥 Import`**.
   - Keep destination set to **`✨ Create as a new playlist`** and enter a name (e.g., *Sunday Soul Brunch*).
   - Paste the copied CSV directly into the **`OR PASTE RAW CONTENT`** box (or upload it as a `.csv` file) and click **`Start Import`** — every song is automatically matched in the catalog and added to your new playlist!

---

## ⌨️ Keyboard Shortcuts

- <kbd>Cmd</kbd> + <kbd>K</kbd> / <kbd>Ctrl</kbd> + <kbd>K</kbd> : Open global catalog search
- <kbd>Esc</kbd> : Close active dialog or modal window

---

## 🛠️ CLI Reference

All features are also available directly via the command-line interface:

| Command | Description | Example |
|---|---|---|
| `web` | Start the Web UI server | `./run.sh web --port 8000` |
| `login` | Authenticate with TIDAL via OAuth | `./run.sh login` |
| `status` | Check authentication status | `./run.sh status` |
| `logout` | Log out and delete stored session | `./run.sh logout` |
| `list` | List all user playlists | `./run.sh list` |
| `show <pl>` | View tracks in a playlist | `./run.sh show "Chill Vibes"` |
| `create <title>` | Create a new playlist (`--public` optional) | `./run.sh create "Workout" -d "High energy" --public` |
| `rename <pl> <title>` | Rename / edit playlist (`--public` / `--private`) | `./run.sh rename "Workout" "Gym Bangers" --public` |
| `visibility <pl>` | Toggle playlist public or private | `./run.sh visibility "1down1" --public` |
| `delete-playlist <pl>` | Delete a playlist | `./run.sh delete-playlist "Old Mix" -y` |
| `copy` | Copy tracks between playlists | `./run.sh copy --from "Pop" --to "Best Of" --indices 0,1,2-5` |
| `move` | Move tracks between playlists | `./run.sh move --from "Inbox" --to "Favorites" --indices 0,3` |
| `split <pl>` | Auto-split playlist (>99 tracks) | `./run.sh split "Massive Library"` |
| `duplicates <pl>` | Check or clean duplicates | `./run.sh duplicates "My Mix" --clean` |
| `remove-local <pl> <dir>` | Scan local folder & remove locally available tracks | `./run.sh remove-local "Chill" ~/Music --dry-run` |
| `export <pl>` | Export playlist to file | `./run.sh export "Chill" -f csv` |
| `import <file>` | Import playlist from file | `./run.sh import "chill_backup.json"` |
| `merge` | Merge multiple playlists | `./run.sh merge --from "Rock,Indie" -t "Rock & Indie"` |
| `shuffle <pl>` | Shuffle tracks on TIDAL | `./run.sh shuffle "Party Mix"` |
| `search <query>` | Search TIDAL catalog | `./run.sh search "Daft Punk"` |

---

## 🧪 Running Tests

```bash
.venv/bin/python3 -m unittest discover -s tests
```

---

## ⚠️ Disclaimer & Limitation of Liability

This free software is provided **"as is"** and is intended strictly as a **testing and evaluation tool** for educational and personal experimentation:

- **No Liability or Responsibility:** The author(s) and contributor(s) accept **no liability or responsibility whatsoever** for any direct, indirect, incidental, or consequential damages, playlist modifications, unintended track removals, loss of data, account restrictions, or API disruptions arising from the use of or inability to use this software.
- **Testing Use Only:** This application is provided for testing and evaluation purposes. Always verify changes and use it entirely at your own discretion and risk.
- **Backups Strongly Recommended:** Before modifying, sorting, splitting, or deduplicating playlists, please use the built-in **Backup & Export** feature to create a local JSON, CSV, or M3U backup of your playlists.
- **Third-Party Services:** This project is an independent open-source tool and is not affiliated with, endorsed by, or sponsored by TIDAL, Aspiro AB, or Spotify AB.

---

## 📌 Project Status & Forking

This project is feature-complete for its intended scope and is provided as a finished utility. Active ongoing feature development or maintenance is not planned.

If you would like to customize, extend, or build upon this tool, you are very welcome to **fork, copy, or adapt the code** freely under the terms of the [MIT License](LICENSE).

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.  
Copyright (c) 2026 magicclue.

See [CHANGELOG.md](CHANGELOG.md) for version history.
