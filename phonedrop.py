"""PhoneDrop - receive photos and videos from an iPhone over Wi-Fi.

Run it, scan the QR code with the iPhone camera, and send files from the
Safari page or from an iOS Shortcut. HEIC photos are converted to JPG.
"""

import base64
import hashlib
import html
import io
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image, ImageOps
import pillow_heif
import qrcode

from icon import draw_icon

pillow_heif.register_heif_opener()

VERSION = "1.0.0"
FROZEN = getattr(sys, "frozen", False)  # True when running from the installed PhoneDrop.exe

# iCloud links to the shareable iOS Shortcuts. Leave empty to show build-it-yourself steps.
SEND_SHORTCUT_LINK = ""
SYNC_SHORTCUT_LINK = ""
README_URL = "https://github.com/plo-sweetP/phonedrop#iphone-shortcuts"

if FROZEN:
    # Installed app: code lives in Program Files (read-only); settings go to %APPDATA%.
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "PhoneDrop"
else:
    APP_DIR = Path(__file__).resolve().parent
    DATA_DIR = APP_DIR
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / "config.json"

if sys.stdout is None:  # windowed .exe has no console; log to a file instead
    sys.stdout = sys.stderr = open(str(DATA_DIR / "phonedrop.log"), "a", encoding="utf-8", buffering=1)
DEFAULT_CONFIG = {
    "port": 8765,
    "save_folder": str(Path.home() / "Pictures" / "iPhone Drop"),
    "convert_heic_to_jpg": True,
    "jpg_quality": 92,
}
INDEX_NAME = ".phonedrop_index.json"
CHUNK = 1024 * 1024

HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
MP4_BRANDS = {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"M4A ", b"3gp4", b"3gp5"}


# ---------------------------------------------------------------- config

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    if not cfg.get("token"):
        cfg["token"] = secrets.token_urlsafe(12)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


CFG = load_config()
SAVE_DIR = Path(os.path.expandvars(CFG["save_folder"]))
SAVE_DIR.mkdir(parents=True, exist_ok=True)
INDEX_PATH = SAVE_DIR / INDEX_NAME
LOCK = threading.Lock()


def load_index():
    if INDEX_PATH.exists():
        try:
            return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"hashes": {}, "last_sync": None}


INDEX = load_index()


def save_index():
    INDEX_PATH.write_text(json.dumps(INDEX), encoding="utf-8")


def set_save_folder(folder):
    """Switch where new files are saved, and remember it in config.json."""
    global SAVE_DIR, INDEX_PATH, INDEX
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with LOCK:
        last_sync = INDEX.get("last_sync")
        SAVE_DIR, INDEX_PATH = folder, folder / INDEX_NAME
        INDEX = load_index()
        # Keep the Sync shortcut's position so it doesn't resend the whole library.
        if not INDEX.get("last_sync"):
            INDEX["last_sync"] = last_sync
        CFG["save_folder"] = str(folder)
        CONFIG_PATH.write_text(json.dumps(CFG, indent=2), encoding="utf-8")
    print("  save folder changed to {}".format(folder))


DIALOG_LOCK = threading.Lock()


def pick_folder_dialog():
    """Show the native Windows folder picker on this PC. Returns a path or None."""
    if not DIALOG_LOCK.acquire(blocking=False):
        return None  # a picker is already open
    try:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)  # appear above the browser
        chosen = filedialog.askdirectory(parent=root, initialdir=str(SAVE_DIR),
                                         title="Choose where PhoneDrop saves photos and videos")
        root.destroy()
        return os.path.normpath(chosen) if chosen else None
    finally:
        DIALOG_LOCK.release()


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- files

def sniff_ext(head):
    if head[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in HEIF_BRANDS:
            return ".heic"
        if brand == b"qt  ":
            return ".mov"
        if brand in MP4_BRANDS:
            return ".mp4"
        if brand == b"avif":
            return ".avif"
    return None


def clean_name(name):
    name = os.path.basename(unquote(name or "")).strip()
    name = "".join(c for c in name if c not in '<>:"/\\|?*' and ord(c) >= 32)
    return name


def unique_path(stem, ext):
    path = SAVE_DIR / (stem + ext)
    n = 1
    while path.exists():
        path = SAVE_DIR / "{}_{}{}".format(stem, n, ext)
        n += 1
    return path


def heic_to_jpg(src, dst):
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)
        exif = img.info.get("exif")
        icc = img.info.get("icc_profile")
        img = img.convert("RGB")
        kwargs = {"quality": CFG["jpg_quality"], "optimize": True}
        if exif:
            kwargs["exif"] = exif
        if icc:
            kwargs["icc_profile"] = icc
        img.save(dst, "JPEG", **kwargs)


def store_upload(rfile, length, filename):
    """Stream the body to a temp file, dedupe, convert, and save it."""
    digest = hashlib.sha1()
    fd, tmp = tempfile.mkstemp(dir=str(SAVE_DIR), prefix=".incoming_")
    head = b""
    try:
        with os.fdopen(fd, "wb") as out:
            remaining = length
            while remaining > 0:
                chunk = rfile.read(min(CHUNK, remaining))
                if not chunk:
                    raise IOError("connection closed early")
                if len(head) < 32:
                    head += chunk[: 32 - len(head)]
                digest.update(chunk)
                out.write(chunk)
                remaining -= len(chunk)

        sha = digest.hexdigest()
        with LOCK:
            if sha in INDEX["hashes"]:
                os.remove(tmp)
                return {"status": "duplicate", "file": INDEX["hashes"][sha]}

        name = clean_name(filename)
        stem, given_ext = os.path.splitext(name)
        ext = sniff_ext(head) or given_ext.lower() or ".bin"
        if not stem:
            stem = datetime.now().strftime("iPhone_%Y%m%d_%H%M%S")

        with LOCK:
            if ext == ".heic" and CFG["convert_heic_to_jpg"]:
                final = unique_path(stem, ".jpg")
                try:
                    heic_to_jpg(tmp, str(final))
                    os.remove(tmp)
                except Exception as exc:  # keep the original if conversion fails
                    print("  HEIC conversion failed ({}), keeping original".format(exc))
                    final = unique_path(stem, ".heic")
                    os.replace(tmp, str(final))
            else:
                final = unique_path(stem, ext)
                os.replace(tmp, str(final))
            INDEX["hashes"][sha] = final.name
            save_index()
        return {"status": "saved", "file": final.name}
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# ---------------------------------------------------------------- web

WEB_DIR = APP_DIR / "web"
PC_NAME = socket.gethostname()
VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".3gp"}
_ICON_CACHE = {}
_THUMB_CACHE = {}


def qr_png_data_uri(text):
    img = qrcode.make(text, box_size=10, border=1)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def base_url():
    return "http://{}:{}".format(lan_ip(), CFG["port"])


def phone_url():
    return "{}/?k={}".format(base_url(), CFG["token"])


def esc(text):
    return html.escape(str(text), quote=True)


def render(name, **values):
    page = (WEB_DIR / name).read_text(encoding="utf-8")
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", value)
    return page


def make_icon(size):
    if size not in _ICON_CACHE:
        buf = io.BytesIO()
        draw_icon(size).convert("RGB").save(buf, "PNG")  # iOS rounds the corners itself
        _ICON_CACHE[size] = buf.getvalue()
    return _ICON_CACHE[size]


def shortcut_address():
    """The single value the iOS Shortcuts need: server address + token."""
    return "{}/s/{}".format(base_url(), CFG["token"])


def received_files():
    files = []
    for entry in os.scandir(str(SAVE_DIR)):
        if entry.is_file() and not entry.name.startswith("."):
            st = entry.stat()
            files.append((st.st_mtime, entry.name, st.st_size))
    files.sort(reverse=True)
    return files


def recent_summary():
    files = received_files()
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return {
        "today": sum(1 for m, _, _ in files if m >= midnight),
        "total": len(files),
        "bytes": sum(sz for _, _, sz in files),
        "folder": str(SAVE_DIR),
        "files": [{"name": n, "video": os.path.splitext(n)[1].lower() in VIDEO_EXTS}
                  for _, n, _ in files[:24]],
    }


def thumbnail(name):
    path = SAVE_DIR / os.path.basename(name)
    if not path.is_file():
        return None
    key = (path.name, path.stat().st_mtime)
    if key not in _THUMB_CACHE:
        try:
            with Image.open(str(path)) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((320, 320))
                buf = io.BytesIO()
                im.convert("RGB").save(buf, "JPEG", quality=80)
                _THUMB_CACHE[key] = buf.getvalue()
        except Exception:
            return None
    return _THUMB_CACHE[key]


def pair_page():
    return render("pair.html", PC=esc(PC_NAME), QR=qr_png_data_uri(phone_url()),
                  ADDRESS=esc(shortcut_address()), FOLDER=esc(SAVE_DIR), VERSION=VERSION)


def shortcut_button(link, label):
    if link:
        return '<a class="btn wide" href="{}">{}</a>'.format(esc(link), label)
    return ('<a class="btn wide ghost" href="{}">How to build it (1 minute)</a>'
            .format(esc(README_URL)))


def phone_page(paired):
    if not paired:
        return render("phone.html", PC=esc(PC_NAME), SHORTCUTS="")
    shortcuts = render(
        "shortcuts.html",
        ADDRESS=esc(shortcut_address()),
        SEND_BUTTON=shortcut_button(SEND_SHORTCUT_LINK, "Get &ldquo;Send to PC via PhoneDrop&rdquo;"),
        SYNC_BUTTON=shortcut_button(SYNC_SHORTCUT_LINK, "Get &ldquo;Sync to PC&rdquo;"),
    )
    return render("phone.html", PC=esc(PC_NAME), SHORTCUTS=shortcuts)


DENIED_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/style.css">
<title>PhoneDrop</title></head><body><main><header class="top"><img src="/icon.png" alt=""><div><h1>PhoneDrop</h1></div></header>
<section class="card hero"><h2>This link has expired</h2><p class="muted">Scan the QR code shown on your PC to connect again.</p></section>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "PhoneDrop/" + VERSION

    def log_message(self, fmt, *args):
        pass  # keep the console quiet; uploads are logged explicitly

    def _send(self, code, body, ctype="text/html; charset=utf-8", cache=False):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def _query(self):
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    def _route(self):
        """Return (path, authorized). Shortcuts use /s/<token>/<action>; the web page uses a header."""
        path = urlparse(self.path).path
        if path.startswith("/s/"):
            parts = path.split("/", 3)  # ['', 's', token, rest]
            token = parts[2] if len(parts) > 2 else ""
            rest = "/" + (parts[3] if len(parts) > 3 else "")
            return rest, secrets.compare_digest(token, CFG["token"])
        token = self.headers.get("X-Token") or self._query().get("k") or ""
        return path, secrets.compare_digest(token, CFG["token"])

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self):
        path, authorized = self._route()
        if path in ("/", "/index.html"):
            if authorized:
                return self._send(200, phone_page(paired=True))
            if "k" in self._query() or self.path.startswith("/s/"):
                return self._send(403, DENIED_PAGE)
            return self._send(200, phone_page(paired=False))
        if path == "/style.css":
            return self._send(200, (WEB_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
        if path in ("/icon.png", "/apple-touch-icon.png", "/favicon.ico"):
            return self._send(200, make_icon(180), "image/png", cache=True)
        if path == "/ping":
            return self._json(200, {"ok": True, "pc": PC_NAME, "version": VERSION})
        if path == "/last-sync":
            if not authorized:
                return self._json(403, {"error": "bad token"})
            # Plain-text date the Shortcut turns into a Date; default = long ago.
            return self._send(200, INDEX.get("last_sync") or "2000-01-01T00:00:00",
                              "text/plain; charset=utf-8")

        # ---- PC-only pages (this computer only, never the phone)
        if path in ("/pair", "/recent", "/thumb"):
            if not self._is_local():
                return self._send(403, DENIED_PAGE)
            if path == "/pair":
                return self._send(200, pair_page())
            if path == "/recent":
                return self._json(200, recent_summary())
            data = thumbnail(self._query().get("f", ""))
            if data is None:
                return self._send(404, "", "text/plain")
            return self._send(200, data, "image/jpeg", cache=True)
        self._send(404, "Not found", "text/plain")

    def do_POST(self):
        path, authorized = self._route()
        if path == "/choose-folder":
            if not self._is_local():
                return self._json(403, {"error": "forbidden"})
            chosen = pick_folder_dialog()
            if chosen:
                try:
                    set_save_folder(chosen)
                except OSError as exc:
                    return self._json(500, {"error": str(exc)})
            return self._json(200, {"changed": bool(chosen), "folder": str(SAVE_DIR)})
        if path == "/open-folder":
            if not self._is_local():
                return self._json(403, {"error": "forbidden"})
            os.startfile(str(SAVE_DIR))
            return self._json(200, {"ok": True})
        if not authorized:
            return self._json(403, {"error": "bad token - rescan the QR code"})
        if path == "/upload":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return self._json(400, {"error": "empty upload"})
            name = self.headers.get("X-Filename") or self._query().get("name") or ""
            try:
                result = store_upload(self.rfile, length, name)
            except Exception as exc:
                print("  ! upload failed: {}".format(exc))
                return self._json(500, {"error": str(exc)})
            mark = "+" if result["status"] == "saved" else "="
            print("  {} {}  ({:.1f} MB)".format(mark, result["file"], length / 1e6))
            return self._json(200, result)
        if path == "/sync-done":
            with LOCK:
                INDEX["last_sync"] = datetime.now().replace(microsecond=0).isoformat()
                save_index()
            print("  sync finished, marked {}".format(INDEX["last_sync"]))
            return self._send(200, INDEX["last_sync"], "text/plain; charset=utf-8")
        self._json(404, {"error": "not found"})


def pair_url():
    return "http://localhost:{}/pair".format(CFG["port"])


def run_tray(server):
    """Show a system-tray icon. Returns False if pystray isn't available."""
    try:
        import pystray
    except ImportError:
        return False

    def quit_app(icon, _item):
        icon.stop()
        server.shutdown()

    menu = pystray.Menu(
        pystray.MenuItem("Open PhoneDrop", lambda *_: webbrowser.open(pair_url()), default=True),
        pystray.MenuItem("Open photos folder", lambda *_: os.startfile(str(SAVE_DIR))),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit PhoneDrop", quit_app),
    )
    pystray.Icon("PhoneDrop", draw_icon(64, rounded=True), "PhoneDrop - ready to receive", menu).run()
    return True


def main():
    port = CFG["port"]
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError:
        # Already running (e.g. started with Windows): just show its page.
        print("Port {} is busy - PhoneDrop may already be running.".format(port))
        webbrowser.open(pair_url())
        return
    print("PhoneDrop {} is running.".format(VERSION))
    print("  Phone page : {}".format(phone_url()))
    print("  Saving to  : {}".format(SAVE_DIR))
    print("  Pair page  : {}  (QR code)".format(pair_url()))
    print("Close this window (or Quit from the tray icon) to stop.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, webbrowser.open, [pair_url()]).start()

    if "--no-tray" in sys.argv:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if not run_tray(server):
            threading.Event().wait()  # no tray available: run until the window is closed
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
