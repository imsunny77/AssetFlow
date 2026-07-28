import os
import threading
import re
from flask import Flask, render_template, request, jsonify, send_from_directory
import yt_dlp

app = Flask(__name__)

FFMPEG_DIR = r"C:\ffmpeg\bin"
os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")

DOWNLOAD_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "youtube")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

progress_store = {}


def sanitize_id(url):
    return re.sub(r"[^a-zA-Z0-9]", "_", url)[-40:]


def make_progress_hook(dl_id, is_playlist=False):
    def hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            speed = d.get("speed") or 0
            eta = d.get("eta") or 0
            percent = round((downloaded / total * 100), 1) if total else 0
            update = {
                "status": "downloading",
                "percent": percent,
                "speed": f"{speed / 1024:.1f} KB/s" if speed else "—",
                "eta": f"{eta}s" if eta else "—",
                "filename": d.get("filename", ""),
            }
            if is_playlist:
                info = d.get("info_dict", {})
                prev = progress_store.get(dl_id, {})
                update["track"] = info.get("playlist_index") or 1
                update["total_tracks"] = info.get("n_entries") or prev.get("total_tracks", "?")
            progress_store[dl_id] = update
        elif d["status"] == "finished":
            prev = progress_store.get(dl_id, {})
            update = {
                "status": "processing",
                "percent": 99,
                "speed": "—",
                "eta": "—",
                "filename": d.get("filename", ""),
            }
            if is_playlist:
                update["track"] = prev.get("track", 1)
                update["total_tracks"] = prev.get("total_tracks", "?")
            progress_store[dl_id] = update
        elif d["status"] == "error":
            progress_store[dl_id] = {
                "status": "error",
                "percent": 0,
                "message": str(d.get("error", "Unknown error")),
            }
    return hook


def do_download(dl_id, url, mode, quality, is_playlist=False):
    try:
        progress_store[dl_id] = {"status": "starting", "percent": 0, "speed": "—", "eta": "—"}

        if is_playlist:
            out_tmpl = os.path.join(
                DOWNLOAD_DIR,
                "%(playlist_title)s",
                "%(playlist_index)s - %(title)s.%(ext)s",
            )
        else:
            out_tmpl = os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s")

        common_opts = {
            "outtmpl": out_tmpl,
            "progress_hooks": [make_progress_hook(dl_id, is_playlist)],
            "quiet": True,
            "no_warnings": True,
            "ffmpeg_location": r"C:\ffmpeg\bin",
            "noplaylist": not is_playlist,
        }

        if mode == "audio":
            ydl_opts = {
                **common_opts,
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "320",
                }],
            }
        else:
            if quality == "max":
                fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
            elif quality == "1080":
                fmt = "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]"
            elif quality == "720":
                fmt = "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]"
            elif quality == "480":
                fmt = "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480]"
            else:
                fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best"

            ydl_opts = {
                **common_opts,
                "format": fmt,
                "merge_output_format": "mp4",
            }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

        progress_store[dl_id] = {"status": "done", "percent": 100, "speed": "—", "eta": "—"}
    except Exception as e:
        progress_store[dl_id] = {"status": "error", "percent": 0, "message": str(e)}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/info", methods=["POST"])
def info():
    url = request.json.get("url", "").strip()
    if not url:
        return jsonify({"error": "No URL provided"}), 400
    try:
        # Fast flat extraction to detect playlist vs single video
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "noplaylist": False}) as ydl:
            meta = ydl.extract_info(url, download=False)

        if meta.get("_type") == "playlist":
            entries = [e for e in (meta.get("entries") or []) if e]
            thumbnail = ""
            if entries:
                vid_id = entries[0].get("id", "")
                thumbnail = entries[0].get("thumbnail") or (
                    f"https://img.youtube.com/vi/{vid_id}/mqdefault.jpg" if vid_id else ""
                )
            return jsonify({
                "type": "playlist",
                "title": meta.get("title", "Unknown Playlist"),
                "thumbnail": thumbnail or meta.get("thumbnail", ""),
                "uploader": meta.get("uploader") or meta.get("channel", ""),
                "count": len(entries),
            })
        else:
            # Single video — re-fetch with full info to get available heights
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                full = ydl.extract_info(url, download=False)
            formats = full.get("formats", [])
            heights = sorted(set(
                f["height"] for f in formats
                if f.get("height") and f.get("vcodec") != "none"
            ), reverse=True)
            return jsonify({
                "type": "video",
                "title": full.get("title", "Unknown"),
                "thumbnail": full.get("thumbnail", ""),
                "duration": full.get("duration_string", ""),
                "uploader": full.get("uploader", ""),
                "heights": heights,
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/download", methods=["POST"])
def download():
    data = request.json
    url = data.get("url", "").strip()
    mode = data.get("mode", "video")
    quality = data.get("quality", "max")
    is_playlist = bool(data.get("is_playlist", False))
    if not url:
        return jsonify({"error": "No URL"}), 400
    dl_id = sanitize_id(url + mode + quality)
    t = threading.Thread(target=do_download, args=(dl_id, url, mode, quality, is_playlist), daemon=True)
    t.start()
    return jsonify({"id": dl_id})


@app.route("/progress/<dl_id>")
def progress(dl_id):
    return jsonify(progress_store.get(dl_id, {"status": "unknown"}))


@app.route("/files")
def files():
    items = []
    for root, dirs, filenames in os.walk(DOWNLOAD_DIR):
        dirs.sort()
        for fname in sorted(filenames):
            path = os.path.join(root, fname)
            rel = os.path.relpath(path, DOWNLOAD_DIR).replace(os.sep, "/")
            size = os.path.getsize(path)
            items.append({"name": rel, "size": round(size / (1024 * 1024), 2)})
    return jsonify(items)


@app.route("/downloads/<path:filename>")
def serve_file(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


if __name__ == "__main__":
    import webbrowser
    webbrowser.open("http://localhost:5757")
    app.run(port=5757, debug=False)
