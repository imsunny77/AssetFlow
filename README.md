# AssetFlow

A local web app for downloading media from YouTube and Instagram. Runs on `localhost:5750`.

## Features

- **YouTube** — download video (up to 4K) or extract audio as MP3 320kbps
- **Instagram** — download photos, carousels, and reels/videos from posts, or batch-download an entire profile. Public content needs no login; add credentials to `.env` for private profiles/posts.

## Requirements

- Python 3.9+
- [FFmpeg](https://ffmpeg.org/download.html) — required for audio extraction and video merging

## Setup

```bash
# Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate       # Windows
# source .venv/bin/activate  # macOS / Linux

# Install dependencies
pip install -r requirements.txt
```

FFmpeg should be at `C:\ffmpeg\bin` (Windows default). Override with the env var:

```
set ASSETFLOW_FFMPEG_DIR=C:\path\to\ffmpeg\bin
```

## Running

```bash
python app.py
# or double-click START.bat on Windows
```

Opens `http://localhost:5750` automatically.

## Usage

### YouTube

1. Paste a YouTube URL and click **Fetch**
2. Choose **Video** or **Audio MP3**, pick quality
3. Click **Download** — progress bar shows speed and ETA
4. File appears in the Downloaded Files list when done

### Instagram

**Posts & Reels** — paste one or more post/reel URLs (one per line) and click **Download**. Supports single photos, carousels, and videos.

**Whole Profile** — enter a username (optionally cap the number of posts) and click **Download** to batch-download their entire feed.

Files are saved as `{username}_{date}_{shortcode}.{ext}`.

#### Private content

Public posts/profiles need no login. To access private profiles or your own private/saved content, add your Instagram credentials to `.env` in the project root:

```
username=your_ig_username
password=your_ig_password
```

The app logs in on first use and caches the session under `.instagram_sessions/` (gitignored) so it won't need to log in again. If Instagram challenges the login with a checkpoint (common for new logins), the error message includes a URL — open it in a browser, complete the verification, then retry.

## Downloads folder

Files are saved directly into `~/Downloads/`:

```
~/Downloads/
├── youtube/      ← YouTube downloads
└── instagram/    ← Instagram downloads
```

Override the root folder with:

```
set ASSETFLOW_DOWNLOAD_DIR=D:\MyDownloads
```

## Configuration

| Env var | Default | Purpose |
|---|---|---|
| `ASSETFLOW_FFMPEG_DIR` | `C:\ffmpeg\bin` | Path to FFmpeg binaries |
| `ASSETFLOW_DOWNLOAD_DIR` | `~/Downloads/assetflow` | Root download folder |

## Dependencies

| Package | Purpose |
|---|---|
| `flask` | Web server |
| `yt-dlp` | YouTube downloads |
| `instaloader` | Instagram photo/video/carousel/profile downloads |
| `requests` | HTTP client (used by instaloader) |
| `python-dotenv` | Reads Instagram credentials from `.env` |
| FFmpeg (system) | Audio extraction, video merging |
