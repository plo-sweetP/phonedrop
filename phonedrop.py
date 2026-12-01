"""PhoneDrop - receive photos and videos from an iPhone over Wi-Fi.

Run it, scan the QR code with the iPhone camera, and send files from the
Safari page or from an iOS Shortcut. HEIC photos are converted to JPG.
"""

import atexit
import base64
import ctypes
import hashlib
import html
import io
import json
import mmap
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from PIL import Image, ImageOps
import pillow_heif
import qrcode

from icon import draw_icon
from updater import Updater
from winfocus import open_folder_in_front
from outbox import Outbox, send_file
from tls import LocalTLS

pillow_heif.register_heif_opener()

# zeroconf sometimes logs a harmless KeyError from its DNS-cache cleanup (an IPv6
# address expiring). It doesn't affect anything; keep it out of phonedrop.log.
import logging  # noqa: E402
logging.getLogger("asyncio").setLevel(logging.CRITICAL)
logging.getLogger("zeroconf").setLevel(logging.CRITICAL)

VERSION = "1.6.1"
FROZEN = getattr(sys, "frozen", False)  # True when running from the installed PhoneDrop.exe

# iCloud links to the shareable iOS Shortcuts. Leave empty to show build-it-yourself steps.
SEND_SHORTCUT_LINK = "https://www.icloud.com/shortcuts/f0769da701a740e79c9ed65db28d8edf"
SYNC_SHORTCUT_LINK = ""
GET_SHORTCUT_LINK = "https://www.icloud.com/shortcuts/80d5ca059a62494ebf703750ced8761d"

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


def save_config():
    CONFIG_PATH.write_text(json.dumps(CFG, indent=2), encoding="utf-8")


UPDATER = Updater(VERSION, FROZEN, CFG, save_config)
OUTBOX = Outbox(DATA_DIR)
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


def hide(path):
    """Give a file/folder the Windows 'hidden' attribute (names starting with '.' aren't hidden there)."""
    if os.name == "nt":
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)  # FILE_ATTRIBUTE_HIDDEN
        except Exception:
            pass


def save_index():
    if os.name == "nt" and INDEX_PATH.exists():
        # Windows won't let us overwrite a hidden file in place: make it normal, write, hide again.
        ctypes.windll.kernel32.SetFileAttributesW(str(INDEX_PATH), 0x80)
    INDEX_PATH.write_text(json.dumps(INDEX), encoding="utf-8")
    hide(INDEX_PATH)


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
    CONVERTER.resume()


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


RESERVED = set()  # final .jpg paths of photos still being converted in the background


def unique_path(stem, ext):
    path = SAVE_DIR / (stem + ext)
    n = 1
    while path.exists() or str(path) in RESERVED:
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


class BackgroundConverter:
    """Converts HEIC -> JPG after the phone already got its answer, so the next photo
    can start uploading right away. Pending work is recorded in the index, so it
    resumes after a restart."""

    def __init__(self, workers=2):
        from concurrent.futures import ThreadPoolExecutor
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="convert")
        self.busy = 0
        self.busy_lock = threading.Lock()

    def submit(self, sha, src, dst, stem):
        with self.busy_lock:
            self.busy += 1
        self.pool.submit(self._run, sha, src, dst, stem)

    def _run(self, sha, src, dst, stem):
        part = os.path.join(os.path.dirname(dst), "." + os.path.basename(dst) + ".part")
        try:
            heic_to_jpg(src, part)
            os.replace(part, dst)
            os.remove(src)
        except Exception as exc:  # keep the original if conversion fails
            print("  HEIC conversion failed for {} ({}), keeping the original".format(os.path.basename(dst), exc))
            for p in (part,):
                if os.path.exists(p):
                    os.remove(p)
            with LOCK:
                keep = unique_path(stem, ".heic")
                if os.path.exists(src):
                    os.replace(src, str(keep))
                    INDEX["hashes"][sha] = keep.name
        finally:
            with LOCK:
                RESERVED.discard(dst)
                INDEX.setdefault("pending", {}).pop(sha, None)
                save_index()
            with self.busy_lock:
                self.busy -= 1

    def resume(self):
        """Finish conversions that were interrupted (PhoneDrop closed or the PC shut down)."""
        with LOCK:
            jobs = dict(INDEX.get("pending", {}))
        for sha, job in jobs.items():
            if os.path.exists(job["src"]):
                with LOCK:
                    RESERVED.add(job["dst"])
                self.submit(sha, job["src"], job["dst"], job.get("stem") or "IMG")
            else:
                with LOCK:
                    INDEX["pending"].pop(sha, None)
                    save_index()
        if jobs:
            print("  resuming {} unfinished photo conversion(s)".format(len(jobs)))


CONVERTER = BackgroundConverter()


def capture_time(path, ext):
    """When a photo/video was taken (EXIF for photos, the 'mvhd' header for videos), or None."""
    try:
        if ext in (".mov", ".mp4", ".m4v"):
            with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                i = mm.find(b"mvhd")
                if i < 0:
                    return None
                if mm[i + 4] == 1:  # version 1: 64-bit times
                    secs = int.from_bytes(mm[i + 8:i + 16], "big")
                else:
                    secs = int.from_bytes(mm[i + 8:i + 12], "big")
                return datetime.fromtimestamp(secs - 2082844800) if secs else None  # 1904 epoch
        with Image.open(path) as im:
            exif = im.getexif()
            value = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal / DateTime
        if value:
            return datetime.strptime(str(value).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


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
            # Shortcuts don't send a filename: name it by when it was taken, like the iPhone does.
            taken = capture_time(tmp, ext)
            prefix = "VID" if ext in (".mov", ".mp4", ".m4v") else "IMG"
            stem = (taken or datetime.now()).strftime(prefix + "_%Y%m%d_%H%M%S")

        if ext == ".heic" and CFG["convert_heic_to_jpg"]:
            # Answer the phone now; convert to JPG in the background.
            with LOCK:
                final = unique_path(stem, ".jpg")
                RESERVED.add(str(final))
                parked = SAVE_DIR / ".converting"
                if not parked.exists():
                    parked.mkdir()
                    hide(parked)
                src = parked / (sha + ".heic")
                os.replace(tmp, str(src))
                INDEX["hashes"][sha] = final.name
                INDEX.setdefault("pending", {})[sha] = {"src": str(src), "dst": str(final), "stem": stem}
                save_index()
            CONVERTER.submit(sha, str(src), str(final), stem)
            return {"status": "saved", "file": final.name}
        with LOCK:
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


# ---------------------------------------------------------------- permanent .local name
#
# The PC's number address (e.g. 10.0.0.55) can change when the router hands out a new one.
# PhoneDrop also announces a fixed name on the Wi-Fi via Bonjour/mDNS (how AirPrint printers
# are found), e.g. http://phonedrop-my-pc.local:8765, so iPhone links keep working.

LOCAL_NAME = CFG.get("local_name") or (
    "phonedrop-" + (re.sub(r"[^a-z0-9-]+", "-", PC_NAME.lower()).strip("-")[:40] or "pc"))


class LocalName:
    def __init__(self):
        self.zc = None
        self.info = None
        self.ip = None
        self.active = False

    def _make_info(self, ip):
        from zeroconf import ServiceInfo
        return ServiceInfo(
            "_http._tcp.local.", "PhoneDrop on {}._http._tcp.local.".format(PC_NAME),
            addresses=[socket.inet_aton(ip)], port=CFG["port"],
            server=LOCAL_NAME + ".local.", properties={"path": "/"})

    def start(self):
        try:
            from zeroconf import IPVersion, Zeroconf
        except ImportError:
            print("  (zeroconf not installed - no permanent .local name)")
            return
        try:
            self.ip = lan_ip()
            self.zc = Zeroconf(ip_version=IPVersion.V4Only)
            self.info = self._make_info(self.ip)
            self.zc.register_service(self.info)
            self.active = True
            threading.Thread(target=self._watch, daemon=True).start()
        except Exception as exc:
            print("  ! could not announce {}.local: {}".format(LOCAL_NAME, exc))

    def _watch(self):
        """Keep the name pointing at the right number if the PC's address changes."""
        while True:
            time.sleep(30)
            ip = lan_ip()
            if ip == self.ip or ip == "127.0.0.1":
                continue
            try:
                self.info = self._make_info(ip)
                self.zc.update_service(self.info)
                self.ip = ip
                print("  network address changed to {}; {}.local updated".format(ip, LOCAL_NAME))
                if SECURE["active"]:
                    TLS.ensure_server_cert(*tls_names())
            except Exception as exc:
                print("  ! could not update .local name: {}".format(exc))

    def stop(self):
        if self.zc:
            try:
                self.zc.unregister_all_services()
                self.zc.close()
            except Exception:
                pass


LOCAL = LocalName()

# ---- Secure mode (optional): https with PhoneDrop's own certificate, see tls.py
HTTPS_PORT = CFG.get("https_port") or CFG["port"] + 1
TLS = LocalTLS(DATA_DIR, PC_NAME)
SECURE = {"active": False}


def tls_names():
    return [LOCAL_NAME + ".local", "localhost"], sorted({lan_ip(), "127.0.0.1"})


def secure_base():
    # Prefer the permanent name; fall back to the number address (also in the certificate).
    host = LOCAL_NAME + ".local" if LOCAL.active else lan_ip()
    return "https://{}:{}".format(host, HTTPS_PORT)


def start_secure_server():
    """Serve the same pages over https on HTTPS_PORT. Returns the server or None."""
    try:
        TLS.ensure_server_cert(*tls_names())
        srv = ThreadingHTTPServer(("0.0.0.0", HTTPS_PORT), Handler)
        # Handshake happens in each request's thread, so a slow phone can't block others.
        srv.socket = TLS.ssl_context().wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
        srv.handle_error = lambda request, address: None  # untrusted-cert probes etc. are normal
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        SECURE["active"] = True
        return srv
    except Exception as exc:
        print("  ! secure mode unavailable: {}".format(exc))
        return None


def local_base():
    return "http://{}.local:{}".format(LOCAL_NAME, CFG["port"])


def shortcut_address(base=None):
    """The single value the iOS Shortcuts need: server address + token."""
    return "{}/s/{}".format(base or base_url(), CFG["token"])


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
    return thumbnail_for(SAVE_DIR / os.path.basename(name))


def thumbnail_for(path):
    path = Path(path)
    if not path.is_file():
        return None
    key = (str(path), path.stat().st_mtime)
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
    if LOCAL.active:
        addresses = ('<div class="field"><label>Permanent address</label><code style="word-break:break-all">{}</code></div>'
                     '<div class="field"><label>Fallback (if your network blocks device names)</label>'
                     '<code style="word-break:break-all">{}</code></div>').format(
                         esc(shortcut_address(local_base())), esc(shortcut_address()))
    else:
        addresses = ('<div class="field"><label>PhoneDrop address</label>'
                     '<code style="word-break:break-all">{}</code></div>').format(esc(shortcut_address()))
    # The QR uses the number address (always reachable); the phone page then
    # switches itself to the permanent .local name when the phone can reach it.
    return render("pair.html", PC=esc(PC_NAME), QR=qr_png_data_uri(phone_url()),
                  QRSEND=qr_png_data_uri(phone_url() + "#frompc"),
                  ADDRESSES=addresses, FOLDER=esc(SAVE_DIR), VERSION=VERSION)


def fast_path(link, name, after=""):
    """If a ready-made iCloud Shortcut link is configured, offer it above the manual steps."""
    if not link:
        return ""
    return ('<div class="fast"><a class="btn wide" href="{}">Get &ldquo;{}&rdquo;</a>{}'
            '<p>Or build it yourself with the steps below.</p></div>').format(esc(link), name, after)


GET_SHORTCUT_NAME = "Get from PC"


def phone_page(paired, base):
    local = esc(local_base()) if LOCAL.active else ""
    secure = esc(secure_base()) if SECURE["active"] else ""
    if not paired:
        return render("phone.html", PC=esc(PC_NAME), VERSION=VERSION, SHORTCUTS="", FROMPC="", LOCAL=local, SECURE=secure)
    address = shortcut_address(base)
    shortcuts = render(
        "shortcuts.html",
        UPLOAD=esc(address + "/upload"),
        LASTSYNC=esc(address + "/last-sync"),
        DONE=esc(address + "/sync-done"),
        SEND_FAST=fast_path(SEND_SHORTCUT_LINK, "Share with PC via PhoneDrop", (
            '<ol class="steps">'
            '<li>Tap the button above, then <b>Add Shortcut</b>.</li>'
            '<li>Copy your upload link: <button class="copy" type="button" data-copy="{0}">'
            '<span>{0}</span><em>Copy</em></button></li>'
            '<li>In <b>Shortcuts</b>, tap <span class="key">•••</span> on <b>Share with PC via PhoneDrop</b>, '
            'tap <b>paste-your-upload-link-here</b>, delete it, and <b>paste</b>. Tap <b>Done</b>.</li>'
            '</ol>').format(esc(address + "/upload"))),
        SEND_OPEN="" if SEND_SHORTCUT_LINK else "open",
        SYNC_FAST=fast_path(SYNC_SHORTCUT_LINK, "Sync to PC"),
    )
    frompc = render("frompc.html", PENDING=esc(address + "/pending"), PC=esc(PC_NAME),
                    GETNAME=esc(GET_SHORTCUT_NAME), GET_FAST=fast_path(GET_SHORTCUT_LINK, GET_SHORTCUT_NAME, (
                        '<p>Tap it, then <b>Add Shortcut</b>. Nothing to paste: PhoneDrop hands it your link. '
                        'Then come back and tap <b>Save all to Photos</b>.</p>')))
    return render("phone.html", PC=esc(PC_NAME), VERSION=VERSION, SHORTCUTS=shortcuts, FROMPC=frompc, LOCAL=local, SECURE=secure)


def outbox_entry(item, base=None):
    """Public info about an outbox item, plus URLs the phone can use."""
    d = Outbox.public(item)
    d["thumb"] = "/outbox-thumb?id={}".format(item["id"]) if item["kind"] == "image" else None
    if base:
        d["url"] = "{}/outbox/{}/{}".format(shortcut_address(base), item["id"], quote(item["name"]))
    return d


DENIED_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/style.css">
<title>PhoneDrop</title></head><body><main><header class="top"><img src="/icon.png" alt=""><div><h1>PhoneDrop</h1></div></header>
<section class="card hero"><h2>This link has expired</h2><p class="muted">Scan the QR code shown on your PC to connect again.</p></section>
</main></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "PhoneDrop/" + VERSION

    def log_message(self, fmt, *args):
        pass  # keep the console quiet; uploads are logged explicitly

    def _send(self, code, body, ctype="text/html; charset=utf-8", cache=False, cors=False):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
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

    def _base(self):
        """Address the phone used: keep the permanent .local name if it came in that way."""
        host = (self.headers.get("Host") or "").lower()
        if re.fullmatch(r"[a-z0-9-]+\.local(:\d+)?", host):
            return "http://{}:{}".format(host.split(":")[0], CFG["port"])
        return base_url()

    def do_GET(self):
        path, authorized = self._route()
        if path in ("/", "/index.html"):
            if authorized:
                return self._send(200, phone_page(paired=True, base=self._base()))
            if "k" in self._query() or self.path.startswith("/s/"):
                return self._send(403, DENIED_PAGE)
            return self._send(200, phone_page(paired=False, base=self._base()))
        if path == "/phonedrop.mobileconfig":
            return self._send(200, TLS.mobileconfig(), "application/x-apple-aspen-config")
        if path == "/style.css":
            return self._send(200, (WEB_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
        if path in ("/icon.png", "/apple-touch-icon.png", "/favicon.ico"):
            return self._send(200, make_icon(180), "image/png", cache=True)
        if path == "/ping":
            # CORS so the phone page can test whether the .local name is reachable.
            return self._send(200, json.dumps({"ok": True, "pc": PC_NAME, "version": VERSION}),
                              "application/json", cors=True)
        if path == "/sync-done":  # GET works too, so the Shortcut needs no Method setting
            if not authorized:
                return self._json(403, {"error": "bad token"})
            return self._mark_synced()
        if path == "/last-sync":
            if not authorized:
                return self._json(403, {"error": "bad token"})
            # Plain-text date the Shortcut turns into a Date; default = long ago.
            return self._send(200, INDEX.get("last_sync") or "2000-01-01T00:00:00",
                              "text/plain; charset=utf-8")

        # ---- PC -> iPhone outbox (the phone needs the token; the PC page is local)
        if path.startswith("/outbox") or path == "/pending":
            if not (authorized or self._is_local()):
                return self._json(403, {"error": "bad token"})
            if path == "/outbox-status":
                OUTBOX.cleanup()
                return self._json(200, {
                    "items": [outbox_entry(i, self._base()) for i in OUTBOX.listing()],
                    "pending": len(OUTBOX.pending()), "shortcut": GET_SHORTCUT_NAME})
            if path == "/pending":
                # One link per line, for the "Get from PC" Shortcut (only what Photos can save).
                links = [outbox_entry(i, self._base())["url"] for i in OUTBOX.pending(photos_only=True)]
                return self._send(200, "\n".join(links), "text/plain; charset=utf-8")
            if path == "/outbox-thumb":
                item = OUTBOX.get(self._query().get("id", ""))
                data = item and thumbnail_for(item["path"])
                if not data:
                    return self._send(404, "", "text/plain")
                return self._send(200, data, "image/jpeg", cache=True)
            if path.startswith("/outbox/"):
                item = OUTBOX.get(path.split("/")[2])
                if not item or not Path(item["path"]).is_file():
                    return self._send(404, "This file is no longer waiting on the PC.", "text/plain")
                try:
                    nomark = self._query().get("nomark") == "1"
                    send_file(self, item, (lambda: None) if nomark else (lambda: self._delivered(item)))
                except (ConnectionError, OSError):
                    pass  # phone stopped downloading (e.g. a video preview); not delivered yet
                return None

        # ---- PC-only pages (this computer only, never the phone)
        if path in ("/pair", "/recent", "/thumb", "/update-status"):
            if not self._is_local():
                return self._send(403, DENIED_PAGE)
            if path == "/pair":
                return self._send(200, pair_page())
            if path == "/recent":
                return self._json(200, recent_summary())
            if path == "/update-status":
                return self._json(200, UPDATER.status())
            data = thumbnail(self._query().get("f", ""))
            if data is None:
                return self._send(404, "", "text/plain")
            return self._send(200, data, "image/jpeg", cache=True)
        self._send(404, "Not found", "text/plain")

    def _delivered(self, item):
        if not item["delivered"]:
            print("  > sent to iPhone: {}".format(item["name"]))
        OUTBOX.mark_delivered(item["id"])

    def do_POST(self):
        path, authorized = self._route()
        if path.startswith("/outbox-"):  # managing the outbox: this PC only
            if not self._is_local():
                return self._json(403, {"error": "forbidden"})
            if path == "/outbox-upload":
                length = int(self.headers.get("Content-Length") or 0)
                name = unquote(self.headers.get("X-Filename") or "file")
                if length <= 0:
                    return self._json(400, {"error": "empty file"})
                try:
                    item = OUTBOX.add_stream(self.rfile, length, name)
                except Exception as exc:
                    return self._json(500, {"error": str(exc)})
                print("  < waiting for iPhone: {}".format(item["name"]))
                return self._json(200, outbox_entry(item))
            if path == "/outbox-add-paths":
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                added = [OUTBOX.add_path(p) for p in json.loads(body.decode("utf-8")).get("paths", [])]
                added = [a for a in added if a]
                for a in added:
                    print("  < waiting for iPhone: {}".format(a["name"]))
                return self._json(200, {"added": len(added)})
            if path == "/outbox-remove":
                return self._json(200, {"removed": OUTBOX.remove(self._query().get("id", ""))})
            if path == "/outbox-clear":
                OUTBOX.clear_delivered()
                return self._json(200, {"ok": True})
            return self._json(404, {"error": "not found"})
        if path in ("/update-check", "/update-now"):
            if not self._is_local():
                return self._json(403, {"error": "forbidden"})
            if path == "/update-check":
                UPDATER.check()
            else:
                UPDATER.install_async()
            return self._json(200, UPDATER.status())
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
            threading.Thread(target=open_folder_in_front, args=(SAVE_DIR,), daemon=True).start()
            return self._json(200, {"ok": True})
        if not authorized:
            print("  ! rejected {} from {}: this phone isn't paired (scan the QR code again)".format(
                path, self.client_address[0]))
            return self._json(403, {"error": "not paired - scan the QR code on the PC again"})
        if path == "/upload":
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return self._json(400, {"error": "empty upload"})
            name = self.headers.get("X-Filename") or self._query().get("name") or ""
            try:
                result = store_upload(self.rfile, length, name)
            except Exception as exc:
                print("  ! upload from {} failed ({} MB, {}): {}".format(
                    self.client_address[0], round(length / 1e6, 1), unquote(name) or "unnamed", exc))
                return self._json(500, {"error": str(exc)})
            if result["status"] == "saved":
                NOTIFY.received(result["file"])
            mark = "+" if result["status"] == "saved" else "="
            print("  {} {}  ({:.1f} MB)".format(mark, result["file"], length / 1e6))
            return self._json(200, result)
        if path == "/sync-done":
            return self._mark_synced()
        if path == "/delivered":  # secure mode: the share sheet saved these
            ids = [i for i in self._query().get("ids", "").split(",") if i]
            for item_id in ids:
                item = OUTBOX.get(item_id)
                if item:
                    self._delivered(item)
            return self._json(200, {"ok": True, "marked": len(ids)})
        self._json(404, {"error": "not found"})

    def _mark_synced(self):
        with LOCK:
            INDEX["last_sync"] = datetime.now().replace(microsecond=0).isoformat()
            save_index()
        print("  sync finished, marked {}".format(INDEX["last_sync"]))
        return self._send(200, INDEX["last_sync"], "text/plain; charset=utf-8")


class ReceivedNotifier:
    """One Windows notification per batch: '5 photos received from iPhone'."""
    QUIET = 4.0  # seconds after the last file before notifying

    def __init__(self):
        self.icon = None
        self.photos = self.videos = 0
        self.timer = None
        self.lock = threading.Lock()

    def received(self, name):
        with self.lock:
            if os.path.splitext(name)[1].lower() in VIDEO_EXTS:
                self.videos += 1
            else:
                self.photos += 1
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(self.QUIET, self._fire)
            self.timer.daemon = True
            self.timer.start()

    def _fire(self):
        with self.lock:
            p, v = self.photos, self.videos
            self.photos = self.videos = 0
        parts = [n for n in ("{} photo{}".format(p, "" if p == 1 else "s") if p else "",
                             "{} video{}".format(v, "" if v == 1 else "s") if v else "") if n]
        if self.icon and parts:
            try:
                self.icon.notify("Saved to {}".format(SAVE_DIR), "{} received from iPhone".format(" and ".join(parts)))
            except Exception:
                pass


NOTIFY = ReceivedNotifier()


def pair_url():
    return "http://localhost:{}/pair".format(CFG["port"])


def run_tray(server, secure_server=None):
    """Show a system-tray icon. Returns False if pystray isn't available."""
    try:
        import pystray
    except ImportError:
        return False

    icon = None

    def shutdown():
        icon.stop()
        LOCAL.stop()
        server.shutdown()
        if secure_server:
            secure_server.shutdown()

    def check_updates(*_):
        def run():
            if UPDATER.check():
                if FROZEN:
                    UPDATER.prompt()
                else:
                    webbrowser.open(UPDATER.page_url)
            elif os.name == "nt":
                msg = UPDATER.error or "You have the latest version ({}).".format(VERSION)
                ctypes.windll.user32.MessageBoxW(None, msg, "PhoneDrop", 0x40 | 0x40000)
        threading.Thread(target=run, daemon=True).start()

    menu = pystray.Menu(
        pystray.MenuItem("Open PhoneDrop", lambda *_: webbrowser.open(pair_url()), default=True),
        pystray.MenuItem("Send files to iPhone…", lambda *_: webbrowser.open(pair_url() + "#send")),
        pystray.MenuItem("Open photos folder", lambda *_: open_folder_in_front(SAVE_DIR)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda _: "Update to {}".format(UPDATER.latest),
                         lambda *_: UPDATER.install_async() if FROZEN else webbrowser.open(UPDATER.page_url),
                         visible=lambda _: UPDATER.available),
        pystray.MenuItem("Check for updates", check_updates),
        pystray.MenuItem("Quit PhoneDrop", lambda *_: shutdown()),
    )
    icon = pystray.Icon("PhoneDrop", draw_icon(64, rounded=True), "PhoneDrop - ready to receive", menu)
    NOTIFY.icon = icon
    UPDATER.quit_app = shutdown
    UPDATER.on_change = icon.update_menu

    def announce_update(ic):
        ic.visible = True
        if "--updated" in sys.argv:
            try:
                ic.notify("PhoneDrop was updated to {}.".format(VERSION), "PhoneDrop")
            except Exception:
                pass

    icon.run(setup=announce_update)
    return True


def send_paths_to_running_app(paths):
    """Explorer 'Send to -> iPhone (PhoneDrop)': hand the files to the running PhoneDrop."""
    req = urllib.request.Request(
        "http://127.0.0.1:{}/outbox-add-paths".format(CFG["port"]),
        data=json.dumps({"paths": paths}).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8")).get("added", 0)


def self_test():
    """`PhoneDrop.exe --self-test`: run in CI on the built app. Exit code 0 = all good."""
    problems = []
    UPDATER.check()
    if UPDATER.error or not UPDATER.latest:
        problems.append("update check: " + (UPDATER.error or "no release found"))
    try:
        buf = io.BytesIO()
        pillow_heif.from_pillow(Image.new("RGB", (8, 8), (200, 50, 50))).save(buf, quality=50)
        Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    except Exception as exc:
        problems.append("HEIC: {}".format(exc))
    try:
        test_tls = LocalTLS(Path(tempfile.mkdtemp()), "self-test")
        test_tls.ensure_server_cert(["phonedrop-test.local"], ["127.0.0.1"])
        test_tls.ssl_context()
        test_tls.mobileconfig()
    except Exception as exc:
        problems.append("secure mode: {}".format(exc))
    try:
        import zeroconf
        zeroconf.Zeroconf  # make sure the package actually loaded
    except Exception as exc:
        problems.append("zeroconf: {}".format(exc))
    print("self-test: " + ("OK (latest release {})".format(UPDATER.latest) if not problems else "; ".join(problems)))
    return 0 if not problems else 1


def main():
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    port = CFG["port"]
    send_paths = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("--")] \
        if "--send" in sys.argv else []
    if send_paths:
        try:
            send_paths_to_running_app(send_paths)
            webbrowser.open(pair_url() + "#send")
            return
        except OSError:
            pass  # PhoneDrop isn't running yet: start it below with these files queued
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError:
        # Already running (e.g. started with Windows): just show its page.
        print("Port {} is busy - PhoneDrop may already be running.".format(port))
        webbrowser.open(pair_url())
        return
    for p in send_paths:
        OUTBOX.add_path(p)
    CONVERTER.resume()
    LOCAL.start()
    atexit.register(LOCAL.stop)
    secure_server = start_secure_server()
    if "--no-update-check" not in sys.argv and not CFG.get("disable_update_check"):
        UPDATER.start_background(prompt=False)  # only shows a note; updating is always optional
    print("PhoneDrop {} is running.".format(VERSION))
    print("  Phone page : {}".format(phone_url()))
    if LOCAL.active:
        print("  Permanent  : {}  (works even if the number address changes)".format(local_base()))
    if SECURE["active"]:
        print("  Secure     : {}  (optional secure mode)".format(secure_base()))
    print("  Saving to  : {}".format(SAVE_DIR))
    print("  Pair page  : {}  (QR code)".format(pair_url()))
    print("Close this window (or Quit from the tray icon) to stop.\n")
    if send_paths:
        threading.Timer(0.8, webbrowser.open, [pair_url() + "#send"]).start()
    elif "--no-browser" not in sys.argv:
        threading.Timer(0.8, webbrowser.open, [pair_url()]).start()

    if "--no-tray" in sys.argv:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if not run_tray(server, secure_server):
            threading.Event().wait()  # no tray available: run until the window is closed
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
