#!/usr/bin/env python3
"""
ItelTube — Classic S60Tube-style local web server for Itel it9310 (Neo R60+)
Clean white/red/blue retro YouTube/S60Tube layout using pure HTML tables
(zero JavaScript required — renders cleanly in Opera Mini 4 & 240x320 screens).

Requires on PATH (or in the same folder as this script):
  - Python 3 (standard library only — no pip packages needed)
  - yt-dlp.exe
  - ffmpeg.exe
"""

import html
import http.server
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8080"))
BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "downloads"
CACHE_DIR.mkdir(exist_ok=True)

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
ALLOWED_FMTS = {"3gp", "mp4", "mp3"}

RESULTS_PER_PAGE = 5
MAX_SEARCH_RESULTS = 30
SEARCH_CACHE_TTL = 600  # 10 minutes
_SEARCH_CACHE = {}
_CACHE_LOCK = threading.Lock()


def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"



def ytdlp_base_cmd():
    cmd = [find_bin("yt-dlp")]
    cookies = BASE_DIR / "cookies.txt"
    if cookies.exists():
        cmd += ["--cookies", str(cookies)]
    return cmd

def find_bin(name: str) -> str:
    local = BASE_DIR / (name + (".exe" if os.name == "nt" else ""))
    if local.exists():
        return str(local)
    found = shutil.which(name)
    return found or name


def safe_filename(title: str, ext: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("_")
    if not clean:
        clean = "video"
    return f"{clean[:40]}.{ext}"


def format_views(v) -> str:
    if not isinstance(v, (int, float)) or v < 0:
        return ""
    if v >= 1_000_000:
        val = v / 1_000_000
        return f"{val:.1f}".rstrip("0").rstrip(".") + " trieu luot xem"
    if v >= 1_000:
        val = v / 1_000
        return f"{val:.1f}".rstrip("0").rstrip(".") + "N luot xem"
    return f"{int(v)} luot xem"


def format_dur(dur) -> str:
    if not isinstance(dur, (int, float)) or dur <= 0:
        return ""
    total = int(dur)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"



def is_valid_yt_channel_url(url: str) -> bool:
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https":
        return False
    if parsed.netloc not in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        return False
    return parsed.path.startswith(("/@", "/channel/", "/c/", "/user/"))


def fetch_channel_videos(chan_url: str, limit: int = 20):
    target = chan_url.rstrip("/")
    if not target.endswith("/videos"):
        target = target + "/videos"
    key = ("chan:" + target.lower(), limit)
    now = time.time()
    with _CACHE_LOCK:
        cached = _SEARCH_CACHE.get(key)
        if cached and (now - cached[0] < SEARCH_CACHE_TTL):
            return cached[1], None

    ytdlp = find_bin("yt-dlp")
    try:
        proc = subprocess.run(
            ytdlp_base_cmd() + ["--flat-playlist", "--dump-json", "--playlist-end", str(limit), target],
            capture_output=True, text=True, timeout=45, encoding="utf-8", errors="replace"
        )
        results = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                info = json.loads(line)
                vid = info.get("id", "")
                if VIDEO_ID_RE.match(vid):
                    results.append(info)
            except Exception:
                pass
    except FileNotFoundError:
        return [], "Khong tim thay yt-dlp.exe trong thu muc hoac PATH."
    except Exception as e:
        return [], f"Loi mo kenh: {e}"

    with _CACHE_LOCK:
        if len(_SEARCH_CACHE) > 30:
            _SEARCH_CACHE.clear()
        _SEARCH_CACHE[key] = (now, results)
    return results, None

def search_videos(q: str, limit: int = MAX_SEARCH_RESULTS):
    key = (q.lower(), limit)
    now = time.time()
    with _CACHE_LOCK:
        cached = _SEARCH_CACHE.get(key)
        if cached and (now - cached[0] < SEARCH_CACHE_TTL):
            return cached[1], None

    ytdlp = find_bin("yt-dlp")
    try:
        proc = subprocess.run(
            ytdlp_base_cmd() + ["--flat-playlist", "--dump-json", f"ytsearch{limit}:{q}"],
            capture_output=True, text=True, timeout=45, encoding="utf-8", errors="replace"
        )
        results = []
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                info = json.loads(line)
                vid = info.get("id", "")
                if VIDEO_ID_RE.match(vid):
                    results.append(info)
            except Exception:
                pass
    except FileNotFoundError:
        return [], "Khong tim thay yt-dlp.exe trong thu muc hoac PATH."
    except Exception as e:
        return [], f"Loi tim kiem: {e}"

    with _CACHE_LOCK:
        if len(_SEARCH_CACHE) > 30:
            _SEARCH_CACHE.clear()
        _SEARCH_CACHE[key] = (now, results)
    return results, None


def render_page(title: str, body_html: str) -> bytes:
    page = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html.escape(title)}</title>
<style>
  body {{ margin:0; padding:8px; background:#ffffff; color:#222222; font-family:Arial, Helvetica, sans-serif; font-size:13px; }}
  .logo {{ margin:2px 0 8px 0; font-size:20px; font-weight:bold; letter-spacing:-0.5px; }}
  .logo a {{ text-decoration:none; color:#111111; }}
  .logo-badge {{ background:#cc181e; color:#ffffff; padding:1px 6px; margin-left:2px; font-size:18px; }}
  .search-tbl {{ width:100%; border-collapse:collapse; margin-bottom:6px; }}
  .search-tbl td {{ padding:0; vertical-align:middle; }}
  .q-input {{ width:98%; padding:5px 6px; font-size:13px; border:1px solid #bbbbbb; background:#ffffff; color:#111111; }}
  .q-btn {{ padding:5px 10px; font-size:13px; border:1px solid #bbbbbb; background:#f2f2f2; color:#222222; font-weight:bold; cursor:pointer; }}
  .sub {{ color:#444444; font-size:12px; margin:4px 0 8px 0; }}
  .row-tbl {{ width:100%; border-collapse:collapse; border-top:1px solid #e5e5e5; margin:0; }}
  .row-tbl td {{ padding:8px 0; vertical-align:top; }}
  .thumb-td {{ width:108px; padding-right:8px !important; }}
  .thumb {{ width:100px; height:62px; border:1px solid #dddddd; display:block; }}
  .meta-line {{ font-size:11px; color:#666666; margin-top:2px; }}
  .dur {{ background:#111111; color:#ffffff; font-size:10px; padding:1px 4px; font-weight:bold; }}
  .tag-v {{ border:1px solid #cccccc; color:#555555; font-size:10px; padding:0 3px; }}
  .v-title {{ color:#167ac6; text-decoration:none; font-size:13px; font-weight:bold; line-height:1.25; }}
  .v-chan {{ color:#881122; font-size:11px; margin:2px 0 4px 0; }}
  .btns {{ margin-top:4px; }}
  .btn-vid {{ display:inline-block; background:#cc181e; color:#ffffff !important; text-decoration:none; padding:2px 7px; margin:0 3px 2px 0; font-size:11px; font-weight:bold; }}
  .btn-mp4 {{ display:inline-block; background:#b71c1c; color:#ffffff !important; text-decoration:none; padding:2px 7px; margin:0 3px 2px 0; font-size:11px; font-weight:bold; }}
  .btn-aud {{ display:inline-block; background:#1565c0; color:#ffffff !important; text-decoration:none; padding:2px 7px; margin:0 3px 2px 0; font-size:11px; font-weight:bold; }}
  .pager {{ border-top:1px solid #e5e5e5; margin-top:8px; padding-top:8px; text-align:center; }}
  .p-btn {{ display:inline-block; border:1px solid #cccccc; background:#f5f5f5; color:#167ac6; text-decoration:none; padding:3px 7px; margin:2px; font-size:12px; font-weight:bold; }}
  .p-cur {{ display:inline-block; border:1px solid #cc181e; background:#cc181e; color:#ffffff; padding:3px 7px; margin:2px; font-size:12px; font-weight:bold; }}
  .box {{ border:1px solid #dddddd; background:#fafafa; padding:8px; margin-bottom:8px; }}
  .foot {{ color:#888888; font-size:11px; text-align:center; margin-top:12px; border-top:1px solid #eeeeee; padding-top:6px; }}
</style>
</head>
<body>
  <div class="logo"><a href="/">Itel<span class="logo-badge">Tube</span></a></div>
  {body_html}
  <div class="foot">ItelTube (S60Tube style) &middot; MP3 64kbps / 3GP &amp; MP4 320x240</div>
</body>
</html>"""
    return page.encode("utf-8")


class ItelTubeHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[{self.address_string()}] {fmt % args}")

    def send_html(self, title: str, body_html: str, status: int = 200):
        data = render_page(title, body_html)
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if parsed.path == "/":
            self.handle_home()
        elif parsed.path == "/search":
            q = (qs.get("q") or [""])[0].strip()
            fmt = (qs.get("fmt") or ["3gp"])[0].lower()
            if fmt not in ALLOWED_FMTS:
                fmt = "3gp"
            try:
                page = max(1, int((qs.get("page") or ["1"])[0]))
            except ValueError:
                page = 1
            try:
                limit = int((qs.get("limit") or [str(MAX_SEARCH_RESULTS)])[0])
                limit = max(10, min(limit, 60))
            except ValueError:
                limit = MAX_SEARCH_RESULTS
            self.handle_search(q, fmt, page, limit)
        elif parsed.path == "/channel":
            chan_url = (qs.get("url") or [""])[0].strip()
            chan_name = (qs.get("name") or [""])[0].strip()
            try:
                page = max(1, int((qs.get("page") or ["1"])[0]))
            except ValueError:
                page = 1
            self.handle_channel(chan_url, chan_name, page)
        elif parsed.path == "/dl":
            vid = (qs.get("id") or [""])[0].strip()
            fmt = (qs.get("fmt") or ["3gp"])[0].lower()
            if not VIDEO_ID_RE.match(vid) or fmt not in ALLOWED_FMTS:
                self.send_html("Loi", "<div class='box'>ID video hoac dinh dang khong hop le.</div>", 400)
                return
            self.handle_download(vid, fmt)
        elif parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        else:
            self.send_html("404", "<div class='box'>Khong tim thay trang.</div>", 404)

    def search_form_html(self, q: str = "", default_fmt: str = "3gp") -> str:
        return (
            "<form action='/search' method='get'>"
            "<table class='search-tbl'><tr>"
            f"<td><input class='q-input' type='text' name='q' value='{html.escape(q)}' placeholder='Nhap tu khoa tim kiem...'></td>"
            "<td style='width:78px; text-align:right;'>"
            f"<input type='hidden' name='fmt' value='{default_fmt}'>"
            "<input type='hidden' name='page' value='1'>"
            "<input class='q-btn' type='submit' value='Tim kiem'></td>"
            "</tr></table></form>"
        )

    def handle_home(self):
        files = sorted(CACHE_DIR.glob("*.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        cache_html = ""
        if files:
            items = []
            for p in files[:10]:
                size_mb = p.stat().st_size / (1024 * 1024)
                m = re.match(r"^([A-Za-z0-9_-]{11})\.(3gp|mp4|mp3)$", p.name)
                if m:
                    vid, ext = m.group(1), m.group(2)
                    bcls = "btn-aud" if ext == "mp3" else "btn-vid"
                    items.append(
                        f"<table class='row-tbl'><tr>"
                        f"<td class='thumb-td'><img class='thumb' src='https://i.ytimg.com/vi/{vid}/default.jpg' alt='Video'></td>"
                        f"<td><div class='v-title'>{html.escape(p.name)}</div>"
                        f"<div class='meta-line'>{size_mb:.2f} MB</div>"
                        f"<div class='btns'><a class='{bcls}' href='/dl?id={vid}&fmt={ext}'>Tai lai .{ext.upper()}</a></div>"
                        f"</td></tr></table>"
                    )
            if items:
                cache_html = "<div class='sub'><b>Da luu san (tai ngay):</b></div>" + "".join(items)

        body = (
            self.search_form_html()
            + "<div class='box'>Go ten bai hat hoac video de tim (khong can copy/paste). "
            + "Chon <b>.3GP</b> cho video nhe nhat tren Itel it9310, <b>.MP4</b> cho video net hon, "
            + "hoac <b>.MP3</b> cho am thanh (64 kbps).</div>"
            + cache_html
        )
        self.send_html("ItelTube", body)

    def handle_search(self, q: str, default_fmt: str, page: int, limit: int):
        if not q:
            self.send_html("ItelTube", self.search_form_html() + "<div class='box'>Hay nhap tu khoa tim kiem.</div>")
            return

        results, err = search_videos(q, limit)
        if err:
            self.send_html("Loi", self.search_form_html(q, default_fmt) + f"<div class='box'>{html.escape(err)}</div>", 500)
            return
        if not results:
            self.send_html("Ket qua", self.search_form_html(q, default_fmt) + f"<div class='box'>Khong tim thay ket qua cho: <b>{html.escape(q)}</b></div>")
            return

        total = len(results)
        total_pages = max(1, math.ceil(total / RESULTS_PER_PAGE))
        page = min(page, total_pages)
        start = (page - 1) * RESULTS_PER_PAGE
        page_items = results[start:start + RESULTS_PER_PAGE]

        q_enc = urllib.parse.quote_plus(q)
        items_html = []
        for r in page_items:
            vid = r["id"]
            title = r.get("title") or vid
            dur_s = format_dur(r.get("duration"))
            views_s = format_views(r.get("view_count"))
            channel = r.get("channel") or r.get("uploader") or ""
            chan_url = r.get("channel_url") or r.get("uploader_url") or ""
            if not chan_url and r.get("channel_id"):
                chan_url = f"https://www.youtube.com/channel/{r['channel_id']}"
            thumb_url = f"https://i.ytimg.com/vi/{vid}/default.jpg"
            dur_badge = f"<span class='dur'>{dur_s}</span>" if dur_s else ""
            meta_parts = []
            if views_s:
                meta_parts.append(html.escape(views_s))
            meta_html = f"<div class='meta-line'>{' &middot; '.join(meta_parts)}</div>" if meta_parts else ""
            if channel and is_valid_yt_channel_url(chan_url):
                c_enc = urllib.parse.quote_plus(chan_url)
                n_enc = urllib.parse.quote_plus(channel)
                chan_html = f"<div class='v-chan'><a style='color:#881122; text-decoration:underline;' href='/channel?url={c_enc}&name={n_enc}&page=1'>{html.escape(channel)}</a></div>"
            elif channel:
                chan_html = f"<div class='v-chan'>{html.escape(channel)}</div>"
            else:
                chan_html = ""

            items_html.append(
                f"<table class='row-tbl'><tr>"
                f"<td class='thumb-td'>"
                f"<img class='thumb' src='{thumb_url}' alt=''>"
                f"<div class='meta-line'><span class='tag-v'>Video</span> {dur_badge}</div>"
                f"</td>"
                f"<td>"
                f"<a class='v-title' href='/dl?id={vid}&fmt=3gp'>{html.escape(title)}</a>"
                f"{meta_html}"
                f"{chan_html}"
                f"<div class='btns'>"
                f"<a class='btn-vid' href='/dl?id={vid}&fmt=3gp'>Video .3GP</a>"
                f"<a class='btn-mp4' href='/dl?id={vid}&fmt=mp4'>.MP4</a>"
                f"<a class='btn-aud' href='/dl?id={vid}&fmt=mp3'>Am thanh .MP3</a>"
                f"</div>"
                f"</td>"
                f"</tr></table>"
            )

        nav = []
        if page > 1:
            nav.append(f"<a class='p-btn' href='/search?q={q_enc}&fmt={default_fmt}&limit={limit}&page={page-1}'>&lt; Truoc</a>")
        nav.append(f"<span class='p-cur'>Trang {page}/{total_pages}</span>")
        if page < total_pages:
            nav.append(f"<a class='p-btn' href='/search?q={q_enc}&fmt={default_fmt}&limit={limit}&page={page+1}'>Tiep &gt;</a>")

        nums = []
        for p_num in range(1, total_pages + 1):
            if p_num == page:
                nums.append(f"<span class='p-cur'>{p_num}</span>")
            else:
                nums.append(f"<a class='p-btn' href='/search?q={q_enc}&fmt={default_fmt}&limit={limit}&page={p_num}'>{p_num}</a>")

        more_btn = ""
        if limit < 60 and page == total_pages:
            more_btn = (
                f"<div style='margin-top:6px;'>"
                f"<a class='p-btn' href='/search?q={q_enc}&fmt={default_fmt}&limit=60&page={page+1}'>+ Tim them toi 60 ket qua</a>"
                f"</div>"
            )

        body = (
            self.search_form_html(q, default_fmt)
            + f"<div class='sub'>Ket qua tim kiem cho <b>\"{html.escape(q)}\"</b> ({total} video)</div>"
            + "".join(items_html)
            + f"<div class='pager'>{''.join(nav)}<br>{''.join(nums)}{more_btn}</div>"
        )
        self.send_html(f"{q} - ItelTube", body)

    def handle_channel(self, chan_url: str, chan_name: str, page: int):
        if not is_valid_yt_channel_url(chan_url):
            self.send_html("Loi kenh", self.search_form_html() + "<div class='box'>Duong dan kenh khong hop le.</div>", 400)
            return

        results, err = fetch_channel_videos(chan_url, limit=20)
        if err:
            self.send_html("Loi kenh", self.search_form_html() + f"<div class='box'>{html.escape(err)}</div>", 500)
            return

        display_name = chan_name or chan_url.rstrip("/").split("/")[-1]
        handle_text = chan_url.replace("https://www.youtube.com", "").replace("https://youtube.com", "")
        chan_header = (
            f"<div class='box'>"
            f"<div style='font-size:15px; font-weight:bold; color:#111111;'>Kenh: {html.escape(display_name)}</div>"
            f"<div class='meta-line'>Dia chi: <b>{html.escape(handle_text)}</b> &middot; {len(results)} video moi nhat</div>"
            f"</div>"
        )

        if not results:
            self.send_html(display_name, self.search_form_html() + chan_header + "<div class='box'>Khong lay duoc danh sach video cua kenh nay.</div>")
            return

        total = len(results)
        total_pages = max(1, math.ceil(total / RESULTS_PER_PAGE))
        page = min(page, total_pages)
        start = (page - 1) * RESULTS_PER_PAGE
        page_items = results[start:start + RESULTS_PER_PAGE]

        items_html = []
        for r in page_items:
            vid = r["id"]
            title = r.get("title") or vid
            dur_s = format_dur(r.get("duration"))
            views_s = format_views(r.get("view_count"))
            thumb_url = f"https://i.ytimg.com/vi/{vid}/default.jpg"
            dur_badge = f"<span class='dur'>{dur_s}</span>" if dur_s else ""
            meta_html = f"<div class='meta-line'>{html.escape(views_s)}</div>" if views_s else ""
            items_html.append(
                f"<table class='row-tbl'><tr>"
                f"<td class='thumb-td'>"
                f"<img class='thumb' src='{thumb_url}' alt=''>"
                f"<div class='meta-line'><span class='tag-v'>Video</span> {dur_badge}</div>"
                f"</td>"
                f"<td>"
                f"<a class='v-title' href='/dl?id={vid}&fmt=3gp'>{html.escape(title)}</a>"
                f"{meta_html}"
                f"<div class='btns'>"
                f"<a class='btn-vid' href='/dl?id={vid}&fmt=3gp'>Video .3GP</a>"
                f"<a class='btn-mp4' href='/dl?id={vid}&fmt=mp4'>.MP4</a>"
                f"<a class='btn-aud' href='/dl?id={vid}&fmt=mp3'>Am thanh .MP3</a>"
                f"</div>"
                f"</td>"
                f"</tr></table>"
            )

        c_enc = urllib.parse.quote_plus(chan_url)
        n_enc = urllib.parse.quote_plus(display_name)
        nav = []
        if page > 1:
            nav.append(f"<a class='p-btn' href='/channel?url={c_enc}&name={n_enc}&page={page-1}'>&lt; Truoc</a>")
        nav.append(f"<span class='p-cur'>Trang {page}/{total_pages}</span>")
        if page < total_pages:
            nav.append(f"<a class='p-btn' href='/channel?url={c_enc}&name={n_enc}&page={page+1}'>Tiep &gt;</a>")

        body = (
            self.search_form_html()
            + chan_header
            + "".join(items_html)
            + f"<div class='pager'>{''.join(nav)}</div>"
        )
        self.send_html(f"Kenh {display_name}", body)

    def handle_download(self, vid: str, fmt: str):
        out_path = CACHE_DIR / f"{vid}.{fmt}"
        if not out_path.exists():
            ytdlp = find_bin("yt-dlp")
            ffmpeg = find_bin("ffmpeg")
            raw_path = CACHE_DIR / f"{vid}_raw.mp4"
            url = f"https://www.youtube.com/watch?v={vid}"
            try:
                if fmt == "mp3":
                    r = subprocess.run(
                        ytdlp_base_cmd() + [
                            "--no-playlist",
                            "--extractor-args", "youtube:player_client=android_vr,android,web",
                            "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                            "--audio-quality", "64K",
                            "--ffmpeg-location", os.path.dirname(ffmpeg) or ".",
                            "-o", str(out_path), url,
                        ],
                        capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace"
                    )
                    if r.returncode != 0:
                        detail = (r.stderr or r.stdout or "Unknown error").strip()[-400:]
                        raise RuntimeError(detail)
                else:
                    if raw_path.exists():
                        raw_path.unlink()
                    r = subprocess.run(
                        ytdlp_base_cmd() + [
                            "--no-playlist",
                            "--extractor-args", "youtube:player_client=android_vr,android,web",
                            "-f", "18/best[height<=360][ext=mp4]/best[height<=480]/worst[height>=240]/best",
                            "-o", str(raw_path), url,
                        ],
                        capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace"
                    )
                    if r.returncode != 0:
                        detail = (r.stderr or r.stdout or "Unknown error").strip()[-400:]
                        raise RuntimeError(detail)
                    if fmt == "3gp":
                        cmd = [
                            ffmpeg, "-y", "-i", str(raw_path),
                            "-vf", "scale=320:240:force_original_aspect_ratio=decrease,pad=320:240:(ow-iw)/2:(oh-ih)/2",
                            "-r", "15", "-c:v", "mpeg4", "-b:v", "180k",
                            "-c:a", "aac", "-ar", "22050", "-ac", "1", "-b:a", "32k",
                            "-movflags", "+faststart", str(out_path)
                        ]
                    else:
                        cmd = [
                            ffmpeg, "-y", "-i", str(raw_path),
                            "-vf", "scale=320:240:force_original_aspect_ratio=decrease,pad=320:240:(ow-iw)/2:(oh-ih)/2",
                            "-r", "20", "-c:v", "mpeg4", "-b:v", "280k",
                            "-c:a", "aac", "-ar", "44100", "-ac", "1", "-b:a", "64k",
                            "-movflags", "+faststart", str(out_path)
                        ]
                    rf = subprocess.run(cmd, capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace")
                    if rf.returncode != 0:
                        detail = (rf.stderr or rf.stdout or "ffmpeg error").strip()[-400:]
                        raise RuntimeError(detail)
                    if raw_path.exists():
                        raw_path.unlink()
            except Exception as e:
                self.send_html(
                    "Loi tai",
                    self.search_form_html()
                    + f"<div class='box'><b>Khong chuyen doi duoc video:</b><br><pre style='white-space:pre-wrap;font-size:11px;'>{html.escape(str(e))}</pre></div>",
                    500
                )
                return

        mime = {"3gp": "video/3gpp", "mp4": "video/mp4", "mp3": "audio/mpeg"}[fmt]
        size = out_path.stat().st_size
        dl_name = safe_filename(vid, fmt)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
        self.end_headers()
        with open(out_path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)


def main():
    ip = get_lan_ip()
    print("=" * 54)
    print("  ItelTube (S60Tube classic white/red) da san sang!")
    print(f"  Listening on 0.0.0.0:{PORT} (Wi-Fi: http://{ip}:{PORT})")
    print(f"  Luu cache video tai: {CACHE_DIR}")
    print("  Nhan Ctrl+C de dung.")
    print("=" * 54)
    server = http.server.ThreadingHTTPServer((HOST, PORT), ItelTubeHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDa dung ItelTube.")


if __name__ == "__main__":
    main()
