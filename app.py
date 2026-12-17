import os
import threading
import re
import json
import time
import urllib.request
import urllib.error
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_from_directory
import yt_dlp

try:
    import instaloader as _instaloader
    from instaloader.__main__ import import_session as _insta_import_session
    _INSTALOADER = True
except ImportError:
    _INSTALOADER = False
    _insta_import_session = None

try:
    from gallery_dl import job as _gdl_job, config as _gdl_config, exception as _gdl_exception
    _GALLERY_DL = True
except ImportError:
    _GALLERY_DL = False

from dotenv import dotenv_values

app = Flask(__name__)

APP_DIR = Path(__file__).resolve().parent
INSTA_ENV = dotenv_values(APP_DIR / ".env")
INSTA_SESSION_DIR = APP_DIR / ".instagram_sessions"

FFMPEG_DIR = os.environ.get("ASSETFLOW_FFMPEG_DIR", r"C:\ffmpeg\bin")
if os.path.isdir(FFMPEG_DIR):
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")

DOWNLOADS = os.environ.get("ASSETFLOW_DOWNLOAD_DIR") or os.path.join(os.path.expanduser("~"), "Downloads")

def _make_dir(name):
    path = os.path.join(DOWNLOADS, name)
    os.makedirs(path, exist_ok=True)
    return path

YT_DIR    = _make_dir("youtube")
INSTA_DIR = _make_dir("instagram")
TW_DIR    = _make_dir("twitter")

SERVICE_DIRS = {"youtube": YT_DIR, "instagram": INSTA_DIR, "twitter": TW_DIR}

progress_store = {}
YOUTUBE_EXTRACTOR_ARGS = {
    "youtube": {
        # tv_embedded and mweb don't require PO tokens; android/ios/web as further fallbacks
        "player_client": ["tv_embedded", "mweb", "android", "ios", "web"],
    }
}
_YT_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?v=|embed/|v/)|youtu\.be/)([^&?#\n]+)"
)
_INSTA_SHORTCODE_RE = re.compile(
    r"instagram\.com/(?:p|reel|tv|reels)/([a-zA-Z0-9_-]+)"
)
_TW_STATUS_RE = re.compile(
    r"(?:twitter|x)\.com/[A-Za-z0-9_]+/status/(\d+)"
)


def sanitize_id(s):
    return re.sub(r"[^a-zA-Z0-9]", "_", s)[-40:]


def clean_yt_url(url):
    """Extract bare watch URL from any YouTube link (strips playlist params, shorts, etc.)."""
    m = _YT_ID_RE.search(url)
    if m:
        vid = m.group(1).split("&")[0].split("?")[0]
        return f"https://www.youtube.com/watch?v={vid}"
    return url


def ffmpeg_opts():
    return {"ffmpeg_location": FFMPEG_DIR} if os.path.isdir(FFMPEG_DIR) else {}


def base_ydl_opts(**extra):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "windowsfilenames": True,
        "restrictfilenames": False,
        "ignoreerrors": False,
    }
    opts.update(ffmpeg_opts())
    opts.update(extra)
    return opts


def make_progress_hook(dl_id):
    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed") or 0
            eta = d.get("eta") or 0
            percent = round((downloaded / total * 100), 1) if total else 0
            progress_store[dl_id] = {
                "status": "downloading",
                "percent": percent,
                "speed": f"{speed / 1024:.1f} KB/s" if speed else "—",
                "eta": f"{eta}s" if eta else "—",
            }
        elif d["status"] == "finished":
            progress_store[dl_id] = {"status": "processing", "percent": 99, "speed": "—", "eta": "—"}
        elif d["status"] == "error":
            progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(d.get("error", "Unknown"))}
    return hook


# ── Hub ───────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html", active="hub")


# ── YouTube ───────────────────────────────────────────────────────────────────

@app.route("/youtube")
def youtube():
    return render_template("youtube.html", active="youtube")


@app.route("/youtube/info", methods=["POST"])
def yt_info():
    data = request.get_json(silent=True) or {}
    url = clean_yt_url(data.get("url", "").strip())
    if not url:
        return jsonify({"error": "No URL provided"}), 400
    try:
        with yt_dlp.YoutubeDL(base_ydl_opts(
            noplaylist=True,
            extractor_args=YOUTUBE_EXTRACTOR_ARGS,
        )) as ydl:
            meta = ydl.extract_info(url, download=False, process=False)
        heights = sorted(set(
            f["height"] for f in meta.get("formats", [])
            if f.get("height") and f.get("vcodec") != "none"
        ), reverse=True)
        return jsonify({
            "title": meta.get("title", "Unknown"),
            "thumbnail": meta.get("thumbnail", ""),
            "duration": meta.get("duration_string", ""),
            "uploader": meta.get("uploader", ""),
            "heights": heights,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _do_yt_download(dl_id, url, mode, quality):
    try:
        url = clean_yt_url(url)
        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}
        opts = {
            "outtmpl": os.path.join(YT_DIR, "%(title)s.%(ext)s"),
            "progress_hooks": [make_progress_hook(dl_id)],
            "noplaylist": True,
            "extractor_args": YOUTUBE_EXTRACTOR_ARGS,
        }
        opts.update(base_ydl_opts())
        if mode == "audio":
            opts.update({
                "format": "bestaudio/best",
                "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "320"}],
            })
        else:
            # Prefer mp4 container but fall back to any format if unavailable
            fmt = {
                "max":  "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
                "1080": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best",
                "720":  "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best",
                "480":  "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best",
            }.get(quality, "bestvideo+bestaudio/best")
            opts.update({"format": fmt, "merge_output_format": "mp4"})
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception as e:
            err = str(e)
            # Format unavailable or images-only error: retry with permissive selector
            if "Requested format is not available" in err or "Only images are available" in err:
                opts["format"] = "bestvideo+bestaudio/best"
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([url])
            else:
                raise
        progress_store[dl_id] = {"status": "done", "percent": 100, "speed": "—", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(e)}


@app.route("/youtube/download", methods=["POST"])
def yt_download():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "No URL"}), 400
    mode = data.get("mode", "video")
    quality = data.get("quality", "max")
    dl_id = sanitize_id(url + mode + quality)
    threading.Thread(target=_do_yt_download, args=(dl_id, url, mode, quality), daemon=True).start()
    return jsonify({"id": dl_id})


# ── Instagram ─────────────────────────────────────────────────────────────────

@app.route("/instagram")
def instagram():
    return render_template("instagram.html", active="instagram")


def _insta_username_configured():
    return INSTA_ENV.get("instagram_username") or INSTA_ENV.get("username")


SUPPORTED_INSTA_BROWSERS = {
    "brave", "chrome", "chromium", "edge", "firefox", "librewolf",
    "opera", "opera_gx", "safari", "vivaldi",
}


def _insta_auth_config():
    username = _insta_username_configured()
    password = INSTA_ENV.get("instagram_password") or INSTA_ENV.get("password")
    browser = (INSTA_ENV.get("instagram_browser") or "").strip().lower()
    if browser and browser not in SUPPORTED_INSTA_BROWSERS:
        browser = ""
    return username, password, browser


# ds_user_id -> {"username": str|None, "ts": float}. Caches the self-lookup so the
# banner doesn't hit Instagram on every page load (and risk the rate wall).
_INSTA_ACCOUNT_CACHE = {}
_INSTA_LOOKUP_RETRY_SECS = 300
_IG_WEB_APP_ID = "936619743392459"  # public Instagram web client id (sent by the site itself)


def _insta_browser_cookies():
    """Read the configured browser's (or cookies file's) instagram.com cookies
    offline, as {name: value}. Returns {} when nothing is configured or readable.
    gallery-dl reads Firefox/Chrome cookie stores itself — no admin, no network."""
    _, _, browser = _insta_auth_config()
    cookies_file = (INSTA_ENV.get("instagram_cookies") or "").strip()
    try:
        if browser and _GALLERY_DL:
            from gallery_dl import cookies as _gdl_cookies
            jar = _gdl_cookies.load_cookies([browser])
        elif cookies_file:
            from http.cookiejar import MozillaCookieJar
            jar = MozillaCookieJar()
            jar.load(cookies_file, ignore_discard=True, ignore_expires=True)
        else:
            return {}
    except Exception:
        return {}
    return {c.name: c.value for c in jar if "instagram" in (c.domain or "")}


def _insta_lookup_username(cookies, ds_user_id):
    """Resolve ds_user_id -> @username via an authenticated self-lookup using the
    session's own cookies. Best-effort: returns None if Instagram declines/throttles."""
    try:
        cookie_hdr = "; ".join(f"{k}={v}" for k, v in cookies.items() if v)
        req = urllib.request.Request(
            f"https://i.instagram.com/api/v1/users/{ds_user_id}/info/",
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
                "X-IG-App-ID": _IG_WEB_APP_ID,
                "X-CSRFToken": cookies.get("csrftoken", ""),
                "Cookie": cookie_hdr,
                "Accept": "*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        return (data.get("user") or {}).get("username")
    except Exception:
        return None


def _insta_active_account():
    """The Instagram account backing the live session (browser/cookies), or None.
    The username is resolved once and cached; a failed lookup is retried sparingly."""
    cookies = _insta_browser_cookies()
    if not cookies.get("sessionid") or not cookies.get("ds_user_id"):
        return None
    ds_user_id = cookies["ds_user_id"]
    cached = _INSTA_ACCOUNT_CACHE.get(ds_user_id)
    now = time.time()
    username = cached["username"] if cached else None
    if username is None and (not cached or now - cached["ts"] > _INSTA_LOOKUP_RETRY_SECS):
        username = _insta_lookup_username(cookies, ds_user_id)
        _INSTA_ACCOUNT_CACHE[ds_user_id] = {"username": username, "ts": now}
    return {"ds_user_id": ds_user_id, "username": username, "session_active": True}


@app.route("/instagram/auth-status")
def insta_auth_status():
    username, password, browser = _insta_auth_config()
    if not username and not browser:
        return jsonify({"configured": False})
    active = _insta_active_account()
    session_file = INSTA_SESSION_DIR / f".session-{username}" if username else None
    return jsonify({
        "configured": True,
        # Prefer the account actually signed in (resolved from the live session);
        # fall back to the .env handle when the lookup hasn't resolved a name.
        "username": (active and active.get("username")) or username,
        "browser": browser,
        "password_login": bool(username and password),
        "session_cached": bool(session_file and session_file.exists()),
        "session_active": bool(active),
        "session_username": active.get("username") if active else None,
        "ds_user_id": active.get("ds_user_id") if active else None,
    })


def _insta_loader():
    """Build an Instaloader instance, logging in from .env credentials when available
    (needed for private profiles/posts). Sessions are cached to disk so login only
    hits the network once. Returns (loader, login_error) — login_error is set (but
    login is not fatal) so callers can surface it if a later anonymous request fails."""
    loader = _instaloader.Instaloader(
        dirname_pattern=str(INSTA_DIR),
        filename_pattern="{profile}_{date_utc}_{shortcode}",
        download_videos=True,
        download_video_thumbnails=False,
        download_comments=False,
        download_geotags=False,
        save_metadata=False,
        compress_json=False,
        post_metadata_txt_pattern="",
    )
    username, password, browser = _insta_auth_config()
    if not username and not browser:
        return loader, None

    INSTA_SESSION_DIR.mkdir(exist_ok=True)
    session_file = INSTA_SESSION_DIR / f".session-{username}" if username else None
    if session_file:
        try:
            loader.load_session_from_file(username, str(session_file))
            return loader, None
        except FileNotFoundError:
            pass

    if browser and _insta_import_session:
        try:
            _insta_import_session(browser, loader, "")
            imported_username = loader.context.username
            if imported_username:
                session_file = INSTA_SESSION_DIR / f".session-{imported_username}"
                loader.save_session_to_file(str(session_file))
            return loader, None
        except Exception as e:
            # Browser-cookie import can fail when the browser is closed, locked,
            # or not logged in. Keep going so public content may still work.
            return loader, f"browser session import from {browser} failed: {e}"

    if not password:
        return loader, None

    try:
        loader.login(username, password)
        loader.save_session_to_file(str(session_file))
        return loader, None
    except Exception as e:
        # Login can fail (checkpoint/2FA challenge, wrong password, rate limit).
        # Fall back to an anonymous context so public content still works.
        return loader, str(e)


def _insta_error_message(e, login_error):
    msg = str(e)
    lower = msg.lower()
    login_lower = (login_error or "").lower()
    if "please wait a few minutes" in lower or "401 unauthorized" in lower:
        if "two-factor authentication required" in login_lower:
            return (
                "Instagram temporarily blocked anonymous GraphQL access, and password login needs 2FA. "
                "Open Instagram in your browser, complete the login/2FA challenge, then set "
                "instagram_browser=chrome (or edge/firefox) in .env and retry after a few minutes."
            )
        if login_error:
            return (
                "Instagram temporarily blocked this request. Wait a few minutes, or reuse a logged-in browser "
                f"session with instagram_browser=chrome/edge/firefox. Login detail: {login_error}"
            )
        return (
            "Instagram temporarily blocked this request. Wait a few minutes, then retry. If it keeps happening, "
            "set instagram_browser=chrome (or edge/firefox) in .env to reuse your logged-in Instagram session."
        )
    if "two-factor authentication required" in lower:
        return (
            "Instagram password login requires 2FA. Complete Instagram login in your browser, then set "
            "instagram_browser=chrome (or edge/firefox) in .env so AssetFlow can reuse that session."
        )
    if login_error:
        return f"{msg} (also, login failed: {login_error})"
    if "login" in lower or "private" in lower:
        msg += " — set instagram_browser=chrome (or edge/firefox) in .env to reuse your browser login"
    return msg


def _insta_gdl_hint():
    """A short, actionable auth hint based on how Instagram is configured in .env."""
    _, _, browser = _insta_auth_config()
    cookies_file = (INSTA_ENV.get("instagram_cookies") or "").strip()
    if browser:
        return (f"Make sure Instagram is logged in on {browser.title()} "
                "(instagram_browser in .env). Private posts also need an account that follows them.")
    if cookies_file:
        return f"Check that the cookies file at instagram_cookies ({cookies_file}) is valid and current."
    return ("Not authenticated — set instagram_browser=firefox (or chrome/edge) in .env, "
            "or instagram_cookies=path\\to\\cookies.txt, to reuse your Instagram login.")


def _insta_gdl_error_message(e):
    text = str(e) or e.__class__.__name__
    return f"{text} — {_insta_gdl_hint()}"


def _insta_gdl_configure(with_auth=True):
    """Reset gallery-dl's global config for Instagram: write into INSTA_DIR (flat),
    and — when with_auth — reuse the logged-in session via browser cookies, a
    cookies.txt file, or username+password from .env (see _insta_auth_config).
    gallery-dl reads Firefox/Chrome cookies itself (no admin needed), which is why
    this is more reliable than instaloader's browser import on Windows."""
    _gdl_config.clear()
    _gdl_config.set(("extractor",), "base-directory", INSTA_DIR)
    _gdl_config.set(("extractor",), "directory", [])            # flat: files land in INSTA_DIR
    _gdl_config.set(("extractor",), "filename",
                    "{username}_{post_shortcode|shortcode|media_id}_{num}.{extension}")
    # Pace requests to dodge Instagram's "wait a few minutes" (401/429) rate wall.
    _gdl_config.set(("extractor", "instagram"), "sleep-request", 2.0)
    if not with_auth:
        return

    username, password, browser = _insta_auth_config()
    cookies_file = (INSTA_ENV.get("instagram_cookies") or "").strip()
    if browser:
        # Reuse the existing Instagram login straight from the browser's cookie store.
        _gdl_config.set(("extractor", "instagram"), "cookies", [browser])
    elif cookies_file:
        _gdl_config.set(("extractor", "instagram"), "cookies", cookies_file)
    elif username and password:
        _gdl_config.set(("extractor", "instagram"), "username", username)
        _gdl_config.set(("extractor", "instagram"), "password", password)


def _do_insta_post(dl_id, url):
    """Download a post/reel (photos, carousels, and videos) via gallery-dl, reusing
    the logged-in Instagram session from the configured browser/cookies (see .env)."""
    try:
        if not _GALLERY_DL:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "gallery-dl not installed — run: pip install gallery-dl"}
            return

        if not _INSTA_SHORTCODE_RE.search(url):
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "Could not extract shortcode from URL"}
            return

        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}
        _insta_gdl_configure(with_auth=True)
        job_obj, counter = _make_gdl_job(url, dl_id)
        job_obj.run()

        if counter["n"] == 0:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "No media downloaded — the post may be private/age-restricted, "
                                                "deleted, or Instagram rate-limited the request. " + _insta_gdl_hint()}
            return
        progress_store[dl_id] = {"status": "done", "percent": 100,
                                 "speed": f"{counter['n']} files", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": _insta_gdl_error_message(e)}


def _do_insta_profile(dl_id, username, max_posts):
    """Batch-download all (or the newest N) posts from a profile via gallery-dl."""
    try:
        if not _GALLERY_DL:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "gallery-dl not installed — run: pip install gallery-dl"}
            return

        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}
        _insta_gdl_configure(with_auth=True)
        profile_url = f"https://www.instagram.com/{username}/"
        job_obj, counter = _make_gdl_job(profile_url, dl_id, max_files=max_posts)
        try:
            job_obj.run()
        except _gdl_exception.StopExtraction:
            pass  # hit the max cap — a normal stop, not an error

        if counter["n"] == 0:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "No media downloaded — the profile may be private/empty, "
                                                "or Instagram rate-limited the request. " + _insta_gdl_hint()}
            return
        progress_store[dl_id] = {"status": "done", "percent": 100,
                                 "speed": f"{counter['n']} files", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": _insta_gdl_error_message(e)}


@app.route("/instagram/download", methods=["POST"])
def insta_download():
    data = request.get_json(silent=True) or {}
    raw = data.get("urls") or ([data.get("url")] if data.get("url") else [])
    urls = [u.strip() for u in raw if u and u.strip()]
    if not urls:
        return jsonify({"error": "No URL"}), 400
    ids = []
    for url in urls:
        dl_id = sanitize_id(url + "post")
        threading.Thread(target=_do_insta_post, args=(dl_id, url), daemon=True).start()
        ids.append(dl_id)
    return jsonify({"ids": ids})


@app.route("/instagram/download_profile", methods=["POST"])
def insta_download_profile():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lstrip("@")
    if not username:
        return jsonify({"error": "No username"}), 400
    max_posts = data.get("max_posts")
    try:
        max_posts = int(max_posts) if max_posts else None
    except (TypeError, ValueError):
        max_posts = None
    dl_id = sanitize_id(username + "profile" + str(max_posts))
    threading.Thread(target=_do_insta_profile, args=(dl_id, username, max_posts), daemon=True).start()
    return jsonify({"id": dl_id, "username": username})


# ── Twitter / X ───────────────────────────────────────────────────────────────

@app.route("/twitter")
def twitter():
    return render_template("twitter.html", active="twitter")


SUPPORTED_TW_BROWSERS = {
    "brave", "chrome", "chromium", "edge", "firefox", "librewolf",
    "opera", "safari", "vivaldi",
}


def _twitter_creds():
    """Twitter/X credentials from .env (separate keys so they don't collide with
    the Instagram username/password). Returns (username, password)."""
    return INSTA_ENV.get("twitter_username"), INSTA_ENV.get("twitter_password")


def _twitter_auth():
    """Resolve how to authenticate to X, preferring an already-logged-in session
    over a stored password. Returns (method, detail):
      - ("browser", "chrome")   → reuse the login cookies from that browser
      - ("cookies", "<path>")   → a cookies.txt file exported from a browser
      - ("login", "<username>") → username/password login (may hit 2FA challenges)
      - (None, None)            → nothing configured; public content only
    """
    browser = (INSTA_ENV.get("twitter_browser") or "").strip().lower()
    if browser in SUPPORTED_TW_BROWSERS:
        return "browser", browser
    cookies = (INSTA_ENV.get("twitter_cookies") or "").strip()
    if cookies:
        return "cookies", cookies
    username, password = _twitter_creds()
    if username and password:
        return "login", username
    return None, None


@app.route("/twitter/auth-status")
def twitter_auth_status():
    method, detail = _twitter_auth()
    handle = (INSTA_ENV.get("twitter_username") or "").lstrip("@")
    if not method:
        return jsonify({"configured": False, "handle": handle})
    return jsonify({"configured": True, "method": method, "detail": detail, "handle": handle})


def _gdl_configure(with_auth=False):
    """Reset gallery-dl's global config and point it at the twitter download dir.
    When with_auth is set, wire up authentication for the twitter extractor
    (required to access your own liked tweets / any private content) using
    whichever method is configured — see _twitter_auth()."""
    _gdl_config.clear()
    _gdl_config.set(("extractor",), "base-directory", TW_DIR)
    _gdl_config.set(("extractor",), "directory", [])            # flat: files land in TW_DIR
    _gdl_config.set(("extractor",), "filename",
                    "{author[name]}_{tweet_id}_{num}.{extension}")
    # Grab both the images and the video from a tweet, and skip retweets' duplicates.
    _gdl_config.set(("extractor", "twitter"), "retweets", False)
    if not with_auth:
        return

    method, detail = _twitter_auth()
    if method == "browser":
        # Pick up the existing X login straight from the browser's cookie store —
        # no password stored, and it avoids the login challenges u/p login trips.
        _gdl_config.set(("extractor", "twitter"), "cookies", [detail])
    elif method == "cookies":
        _gdl_config.set(("extractor", "twitter"), "cookies", detail)
    elif method == "login":
        username, password = _twitter_creds()
        _gdl_config.set(("extractor", "twitter"), "username", username)
        _gdl_config.set(("extractor", "twitter"), "password", password)


def _make_gdl_job(url, dl_id, max_files=None):
    """Build a gallery-dl DownloadJob that reports progress into progress_store
    and stops after max_files media files (when a cap is given)."""
    store = progress_store
    counter = {"n": 0}

    class _ProgressJob(_gdl_job.DownloadJob):
        def handle_url(self, u, kwdict):
            super().handle_url(u, kwdict)
            counter["n"] += 1
            n = counter["n"]
            store[dl_id] = {
                "status": "downloading",
                "percent": round(n / max_files * 100) if max_files else 50,
                "speed": f"{n}/{max_files} files" if max_files else f"{n} files",
                "eta": "—",
            }
            if max_files and n >= max_files:
                raise _gdl_exception.StopExtraction()

    return _ProgressJob(url), counter


def _do_twitter_download(dl_id, url):
    """Download all media (photos + video) from a single tweet/X status link."""
    try:
        if not _GALLERY_DL:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "gallery-dl not installed — run: pip install gallery-dl"}
            return

        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}
        # Auth isn't required for public tweets, but include it when present so
        # media from protected/age-gated accounts still downloads.
        _gdl_configure(with_auth=True)
        job_obj, counter = _make_gdl_job(url, dl_id)
        job_obj.run()

        if counter["n"] == 0:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "No media found at that URL (tweet may be text-only, deleted, or protected)"}
            return
        progress_store[dl_id] = {"status": "done", "percent": 100, "speed": f"{counter['n']} files", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(e)}


def _do_twitter_likes(dl_id, max_files):
    """Download media from your own liked tweets. Requires twitter_username /
    twitter_password in .env (X only exposes the likes timeline when logged in)."""
    try:
        if not _GALLERY_DL:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "gallery-dl not installed — run: pip install gallery-dl"}
            return

        method, detail = _twitter_auth()
        if not method:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "Not logged in — set twitter_browser=chrome (or edge/firefox) in .env to reuse your browser's X login, or add twitter_username/twitter_password"}
            return

        # X only serves the likes timeline for the account itself, and gallery-dl
        # needs the handle to locate it. It's not secret, so keep it separate from
        # the auth method (browser cookies / cookies file / password).
        handle = (INSTA_ENV.get("twitter_username") or "").strip().lstrip("@")
        if not handle:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "Set twitter_username to your X handle in .env so we know whose likes to download"}
            return

        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}
        _gdl_configure(with_auth=True)
        likes_url = f"https://x.com/{handle}/likes"
        job_obj, counter = _make_gdl_job(likes_url, dl_id, max_files=max_files)
        try:
            job_obj.run()
        except _gdl_exception.StopExtraction:
            pass  # hit the max cap — a normal stop, not an error

        progress_store[dl_id] = {"status": "done", "percent": 100,
                                 "speed": f"{counter['n']} files", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(e)}


@app.route("/twitter/download", methods=["POST"])
def twitter_download():
    data = request.get_json(silent=True) or {}
    raw = data.get("urls") or ([data.get("url")] if data.get("url") else [])
    urls = [u.strip() for u in raw if u and u.strip()]
    if not urls:
        return jsonify({"error": "No URL"}), 400
    ids = []
    for url in urls:
        dl_id = sanitize_id(url + "tweet")
        threading.Thread(target=_do_twitter_download, args=(dl_id, url), daemon=True).start()
        ids.append(dl_id)
    return jsonify({"ids": ids})


@app.route("/twitter/download_likes", methods=["POST"])
def twitter_download_likes():
    data = request.get_json(silent=True) or {}
    max_files = data.get("max_files")
    try:
        max_files = int(max_files) if max_files else None
    except (TypeError, ValueError):
        max_files = None
    dl_id = sanitize_id("twitterlikes" + str(max_files))
    threading.Thread(target=_do_twitter_likes, args=(dl_id, max_files), daemon=True).start()
    return jsonify({"id": dl_id})


# ── Shared ────────────────────────────────────────────────────────────────────

@app.route("/progress/<dl_id>")
def progress(dl_id):
    return jsonify(progress_store.get(dl_id, {"status": "unknown"}))


@app.route("/files/<service>")
def files(service):
    directory = SERVICE_DIRS.get(service, INSTA_DIR)
    items = []
    try:
        for f in sorted(os.listdir(directory)):
            p = os.path.join(directory, f)
            if os.path.isfile(p):
                items.append({"name": f, "size": round(os.path.getsize(p) / (1024 * 1024), 2)})
    except Exception:
        pass
    return jsonify(items)


@app.route("/downloads/<service>/<path:filename>")
def serve_file(service, filename):
    directory = SERVICE_DIRS.get(service, INSTA_DIR)
    return send_from_directory(directory, filename, as_attachment=True)


if __name__ == "__main__":
    import webbrowser
    webbrowser.open("http://localhost:5750")
    app.run(port=5750, debug=False)
