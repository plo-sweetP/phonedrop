"""PhoneDrop - receive photos and videos from an iPhone over Wi-Fi.

Run it, scan the QR code with the iPhone camera, and send files from the
Safari page or from an iOS Shortcut. HEIC photos are converted to JPG.
"""

import hashlib
import io
import json
import os
import secrets
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image, ImageOps
import pillow_heif
import qrcode

pillow_heif.register_heif_opener()

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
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

def qr_png_data_uri(text):
    img = qrcode.make(text, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    import base64
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def base_url():
    return "http://{}:{}".format(lan_ip(), CFG["port"])


def phone_url():
    return "{}/?k={}".format(base_url(), CFG["token"])


PAGE_STYLE = """
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="apple-mobile-web-app-capable" content="yes">
<style>
:root{--bg:#f5f5f7;--card:#fff;--text:#1d1d1f;--muted:#6e6e73;--accent:#0071e3;--ok:#1a7f37;--err:#c62828}
@media (prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--text:#f5f5f7;--muted:#98989d;--accent:#0a84ff;--ok:#30d158;--err:#ff453a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{max-width:640px;margin:0 auto;padding:24px 16px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:28px 0 8px}
.muted{color:var(--muted)}.card{background:var(--card);border-radius:14px;padding:18px;margin:14px 0}
.btn{display:block;width:100%;padding:16px;border:0;border-radius:12px;background:var(--accent);color:#fff;font-size:18px;font-weight:600;text-align:center;cursor:pointer}
code{background:var(--bg);padding:2px 6px;border-radius:6px;word-break:break-all;font-size:14px}
ol{padding-left:22px}li{margin:6px 0}
.bar{height:8px;background:var(--bg);border-radius:4px;overflow:hidden;margin:10px 0}.bar div{height:100%;width:0;background:var(--accent);transition:width .2s}
#log{font-size:14px;max-height:260px;overflow:auto}.ok{color:var(--ok)}.err{color:var(--err)}
img.qr{display:block;margin:12px auto;width:260px;height:260px;image-rendering:pixelated;background:#fff;padding:8px;border-radius:10px}
</style>"""


def pair_page():
    url = phone_url()
    return """<!doctype html><html><head><meta charset="utf-8"><title>PhoneDrop</title>{style}</head><body><main>
<h1>PhoneDrop</h1><p class="muted">Saving to <code>{folder}</code></p>
<div class="card"><p><b>Scan this with your iPhone camera</b> (same Wi-Fi as this PC).</p>
<img class="qr" src="{qr}" alt="QR code"><p class="muted" style="text-align:center"><code>{url}</code></p></div>
<div class="card"><b>For the iOS Shortcut</b>
<p>Upload URL: <code>{base}/upload</code><br>Token: <code>{token}</code></p>
<p class="muted">The same details are shown on the iPhone page after scanning. Setup steps are in README.md.</p></div>
<p class="muted">Keep the PhoneDrop window open while sending. If the iPhone can't connect, set this PC's Wi-Fi network to <b>Private</b> and allow Python through the firewall.</p>
</main></body></html>""".format(style=PAGE_STYLE, folder=SAVE_DIR, qr=qr_png_data_uri(url), url=url,
                                base=base_url(), token=CFG["token"])


def phone_page(show_token):
    if show_token:
        shortcut_info = """<p>Upload URL:<br><code>{base}/upload</code></p>
<p>Token:<br><code>{token}</code></p>""".format(base=base_url(), token=CFG["token"])
    else:
        shortcut_info = '<p class="muted">Scan the QR code on your PC again to see the Shortcut details.</p>'
    return """<!doctype html><html><head><meta charset="utf-8"><title>PhoneDrop</title>{style}</head><body><main>
<h1>Send to PC</h1><p class="muted">Photos and videos go straight to your PC.</p>
<div class="card">
<label class="btn" for="pick">Choose photos &amp; videos</label>
<input id="pick" type="file" accept="image/*,video/*" multiple hidden>
<div class="bar"><div id="fill"></div></div><div id="status" class="muted">Ready.</div>
<div id="log"></div></div>

<h2>Make it one tap</h2>
<div class="card"><p><b>Home screen:</b> tap Share &rarr; <b>Add to Home Screen</b>. You get a PhoneDrop icon that opens this page.</p>
<p><b>Share sheet &amp; sync shortcuts:</b> use these values when building the Shortcuts (steps in README.md):</p>
{shortcut_info}</div>

<script>
const TOKEN = new URLSearchParams(location.search).get('k') || localStorage.getItem('pd_token') || '';
if (TOKEN) {{ try {{ localStorage.setItem('pd_token', TOKEN); }} catch (e) {{}} }}
else {{ document.getElementById('status').textContent = 'Not paired yet: scan the QR code on your PC.'; }}
const pick = document.getElementById('pick'), fill = document.getElementById('fill'),
      status = document.getElementById('status'), log = document.getElementById('log');
function line(text, cls) {{ const d = document.createElement('div'); d.textContent = text; d.className = cls; log.prepend(d); }}
pick.addEventListener('change', async () => {{
  const files = [...pick.files]; let done = 0, saved = 0, dup = 0, failed = 0;
  const total = files.reduce((a, f) => a + f.size, 0); let sent = 0;
  for (const f of files) {{
    status.textContent = `Sending ${{done + 1}} of ${{files.length}}: ${{f.name}}`;
    try {{
      const r = await fetch('/upload', {{ method: 'POST', body: f,
        headers: {{ 'X-Token': TOKEN, 'X-Filename': encodeURIComponent(f.name) }} }});
      const j = await r.json();
      if (!r.ok) throw new Error(j.error || r.status);
      if (j.status === 'duplicate') {{ dup++; line(`${{f.name}}: already on PC`, 'muted'); }}
      else {{ saved++; line(`${{f.name}} \\u2192 ${{j.file}}`, 'ok'); }}
    }} catch (e) {{ failed++; line(`${{f.name}}: failed (${{e.message}})`, 'err'); }}
    done++; sent += f.size; fill.style.width = (total ? 100 * sent / total : 100) + '%';
  }}
  status.textContent = `Done: ${{saved}} saved, ${{dup}} already there, ${{failed}} failed.`;
  pick.value = '';
}});
</script></main></body></html>""".format(style=PAGE_STYLE, shortcut_info=shortcut_info)


DENIED_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>PhoneDrop</title>{}</head><body><main>
<h1>PhoneDrop</h1><div class="card">Scan the QR code shown on your PC to connect.</div></main></body></html>""".format(PAGE_STYLE)


class Handler(BaseHTTPRequestHandler):
    server_version = "PhoneDrop/1.0"

    def log_message(self, fmt, *args):
        pass  # keep the console quiet; uploads are logged explicitly

    def _send(self, code, body, ctype="text/html; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def _query(self):
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}

    def _authorized(self):
        token = self.headers.get("X-Token") or self._query().get("k") or ""
        return secrets.compare_digest(token, CFG["token"])

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/pair":
            if not self._is_local():
                return self._send(403, DENIED_PAGE)
            return self._send(200, pair_page())
        if path in ("/", "/index.html"):
            # The page itself carries the token in localStorage, so allow a bare "/"
            # (home-screen launch); uploads still require the token.
            if self._authorized():
                return self._send(200, phone_page(show_token=True))
            if "k" in self._query():
                return self._send(403, DENIED_PAGE)
            return self._send(200, phone_page(show_token=False))
        if path == "/last-sync":
            if not self._authorized():
                return self._json(403, {"error": "bad token"})
            # Plain text date the Shortcut can turn into a Date; default = long ago.
            return self._send(200, INDEX.get("last_sync") or "2000-01-01T00:00:00",
                              "text/plain; charset=utf-8")
        if path == "/ping":
            return self._json(200, {"ok": True})
        self._send(404, "Not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        if not self._authorized():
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


def main():
    port = CFG["port"]
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError:
        print("Port {} is busy - PhoneDrop may already be running.".format(port))
        webbrowser.open("http://localhost:{}/pair".format(port))
        return
    print("PhoneDrop is running.")
    print("  Phone page : {}".format(phone_url()))
    print("  Saving to  : {}".format(SAVE_DIR))
    print("  Pair page  : http://localhost:{}/pair  (QR code)".format(port))
    print("Close this window to stop.\n")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, webbrowser.open, ["http://localhost:{}/pair".format(port)]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
