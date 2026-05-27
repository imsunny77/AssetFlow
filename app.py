import os
import threading
import re
import time
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_from_directory
import yt_dlp

try:
    import instaloader as _instaloader
    import requests as _requests
    _INSTALOADER = True
except ImportError:
    _INSTALOADER = False

app = Flask(__name__)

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


def _do_insta_images(dl_id, url):
    """Download images from an Instagram post using instaloader (mirrors reference implementation)."""
    try:
        if not _INSTALOADER:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "instaloader not installed — run: pip install instaloader"}
            return

        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}

        m = _INSTA_SHORTCODE_RE.search(url)
        if not m:
            progress_store[dl_id] = {"status": "error", "percent": 0,
                                     "message": "Could not extract shortcode from URL"}
            return

        shortcode = m.group(1)
        loader = _instaloader.Instaloader(
            download_videos=False,
            download_video_thumbnails=False,
            download_comments=False,
            download_geotags=False,
            save_metadata=False,
            compress_json=False,
            post_metadata_txt_pattern="",
        )
        post = _instaloader.Post.from_shortcode(loader.context, shortcode)

        nodes = list(post.get_sidecar_nodes()) if post.typename == "GraphSidecar" else [post]
        image_nodes = [n for n in nodes if not n.is_video]
        total = len(image_nodes)

        saved = 0
        for i, node in enumerate(image_nodes):
            progress_store[dl_id] = {
                "status": "downloading",
                "percent": round(i / total * 100) if total else 0,
                "speed": f"{saved}/{total} images",
                "eta": "—",
            }
            img_url = node.display_url
            low = img_url.lower()
            ext = "png" if ".png" in low else "webp" if ".webp" in low else "jpg"
            fname = f"{post.owner_username}_{shortcode}_{i + 1}.{ext}"
            fpath = os.path.join(INSTA_DIR, fname)
            resp = _requests.get(img_url, timeout=30)
            resp.raise_for_status()
            with open(fpath, "wb") as f:
                f.write(resp.content)
            mtime = time.mktime(post.date_utc.timetuple())
            os.utime(fpath, (mtime, mtime))
            saved += 1

        progress_store[dl_id] = {"status": "done", "percent": 100, "speed": "—", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(e)}


@app.route("/instagram/download", methods=["POST"])
def insta_download():
    data = request.get_json(silent=True) or {}
    raw = data.get("urls") or ([data.get("url")] if data.get("url") else [])
    urls = [u.strip() for u in raw if u and u.strip()]
    if not urls:
        return jsonify({"error": "No URL"}), 400
    ids = []
    for url in urls:
        dl_id = sanitize_id(url + "images")
        threading.Thread(target=_do_insta_images, args=(dl_id, url), daemon=True).start()
        ids.append(dl_id)
    return jsonify({"ids": ids})


# ── Shared ────────────────────────────────────────────────────────────────────

@app.route("/progress/<dl_id>")
def progress(dl_id):
    return jsonify(progress_store.get(dl_id, {"status": "unknown"}))


@app.route("/files/<service>")
def files(service):
    directory = YT_DIR if service == "youtube" else INSTA_DIR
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
    directory = YT_DIR if service == "youtube" else INSTA_DIR
    return send_from_directory(directory, filename, as_attachment=True)


if __name__ == "__main__":
    import webbrowser
    webbrowser.open("http://localhost:5750")
    app.run(port=5750, debug=False)
