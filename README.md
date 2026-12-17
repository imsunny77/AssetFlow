# AssetFlow

A local web app for downloading media from YouTube, Instagram, and Twitter/X. Runs on `localhost:5750`.

## Features

- **YouTube** — download video (up to 4K) or extract audio as MP3 320kbps
- **Instagram** — download photos, carousels, and reels/videos from posts, or batch-download an entire profile. Public content needs no login; add credentials to `.env` for private profiles/posts.
- **Twitter/X** — download photos, GIFs, and videos from any tweet by link, or batch-download the media from every tweet you've liked. Tweet media needs no login; liked content requires credentials in `.env`.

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

Public posts/profiles need no login, although Instagram may temporarily rate-limit anonymous requests. For private content, 2FA accounts, or fewer anonymous 401 errors, log into Instagram in your browser and add this to `.env` in the project root:

```
instagram_browser=chrome
```

Supported browser values include `chrome`, `edge`, `firefox`, `brave`, `chromium`, `opera`, `opera_gx`, `safari`, and `vivaldi`. The app imports that browser session on first use and caches it under `.instagram_sessions/`.

Password login is still available for accounts that do not require a challenge:

```
instagram_username=your_ig_username
instagram_password=your_ig_password
```

The legacy `username=` and `password=` keys still work. If Instagram asks for two-factor authentication, complete login in your browser and use `instagram_browser=` instead.

### Twitter/X

**Tweet Media** — paste one or more tweet/status URLs (one per line) and click **Download**. Downloads all photos, GIFs, and videos attached to each tweet.

**Liked Media** — click **Download Likes** to pull the media from every tweet you've liked (optionally cap the number of media files). This reads your own likes timeline, which X only exposes when logged in, so it requires credentials (see below).

Files are saved as `{author}_{tweet_id}_{num}.{ext}`.

#### Liked / protected content

Public tweet media needs no login. Liked media (and media from protected accounts you follow) needs a logged-in session. The **recommended** way — like Instagram's cached session — is to reuse the X login you already have in your browser. Add these `twitter_`-prefixed keys to `.env` (prefixed so they don't collide with the Instagram ones):

```
twitter_browser=chrome        # or edge, firefox, brave, opera, vivaldi, safari…
twitter_username=your_x_handle
```

Make sure you're logged into x.com in that browser, then click **Download Likes**. No password is stored — gallery-dl reads the session cookies straight from the browser, which also avoids the 2FA / suspicious-login challenges that password login trips. `twitter_username` is just your handle (not secret); it tells the app *whose* likes to fetch, since X only exposes a likes timeline to its own account.

**Alternatives** (checked in this order — first one present wins):

| Keys in `.env` | Method |
|---|---|
| `twitter_browser=chrome` | Reuse that browser's X login session *(recommended)* |
| `twitter_cookies=C:\path\cookies.txt` | A cookies.txt file exported from a browser |
| `twitter_username=…` + `twitter_password=…` | Username/password login (may hit 2FA challenges) |

> **Chrome note:** recent Chrome versions encrypt their cookie store (App-Bound Encryption), which can block cookie reads while Chrome is running. If `twitter_browser=chrome` fails, close Chrome and retry, use `firefox`, or fall back to a `twitter_cookies` export.

Authentication is handled by [gallery-dl](https://github.com/mikf/gallery-dl).

## Downloads folder

Files are saved directly into `~/Downloads/`:

```
~/Downloads/
├── youtube/      ← YouTube downloads
├── instagram/    ← Instagram downloads
└── twitter/      ← Twitter/X downloads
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
| `gallery-dl` | Twitter/X tweet media & liked-media downloads |
| `requests` | HTTP client (used by instaloader) |
| `python-dotenv` | Reads Instagram & Twitter credentials from `.env` |
| FFmpeg (system) | Audio extraction, video merging |
