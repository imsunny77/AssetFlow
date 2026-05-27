# AssetFlow

A local web app for downloading media from YouTube and Instagram. Runs on `localhost:5750`.

## Features

- **YouTube** — download video (up to 4K) or extract audio as MP3 320kbps
- **Instagram** — download photos and carousels from public posts (no login needed)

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

Paste one or more public post URLs (one per line) and click **Download**. No login required.

Supports single photos and carousel posts. Files are saved as `{username}_{shortcode}_{n}.jpg`.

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
| `yt-dlp` | YouTube downloads + Instagram video/audio |
| `instaloader` | Instagram image and carousel downloads |
| `requests` | HTTP client for image downloads |
| FFmpeg (system) | Audio extraction, video merging |
