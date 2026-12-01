"""Self-update for PhoneDrop: check GitHub Releases, download the installer, run it.

Only the installed app (PhoneDrop.exe) installs updates. Running from source just
reports that a newer version exists, with a link to the release page.
"""

import ctypes
import hashlib
import json
import os
import re
import ssl
import tempfile
import threading
import time
import urllib.request

REPO = "plo-sweetP/phonedrop"
API_URL = "https://api.github.com/repos/{}/releases/latest".format(REPO)
ASSET_RE = re.compile(r"^PhoneDrop-Setup-[\d.]+\.exe$")
CHECK_EVERY = 12 * 3600


def _ssl_context():
    """HTTPS trust store. Prefer certifi's CA bundle (shipped inside the .exe): the
    Windows store on some PCs lacks GitHub's intermediate certificate, which made
    update checks fail with CERTIFICATE_VERIFY_FAILED."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


SSL_CONTEXT = _ssl_context()


def _open(req, timeout):
    return urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT)


def parse_version(text):
    return tuple(int(n) for n in re.findall(r"\d+", text or "")[:3]) or (0,)


class Updater:
    def __init__(self, current, frozen, cfg, save_cfg, log=print):
        self.current = current
        self.frozen = frozen
        self.cfg = cfg
        self.save_cfg = save_cfg
        self.log = log
        self.quit_app = None        # set by the app: closes PhoneDrop before the installer runs
        self.on_change = None       # set by the app: refresh tray menu, etc.
        self.latest = None          # e.g. "1.3.0"
        self.page_url = "https://github.com/{}/releases/latest".format(REPO)
        self.asset = None           # {"url", "name", "size", "sha256"}
        self.state = "idle"         # idle | checking | downloading | installing | error
        self.progress = 0.0
        self.error = ""
        self.checked_at = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------ status

    @property
    def available(self):
        return bool(self.latest) and parse_version(self.latest) > parse_version(self.current)

    def status(self):
        return {
            "current": self.current, "latest": self.latest, "available": self.available,
            "can_install": self.available and self.frozen and bool(self.asset),
            "page_url": self.page_url, "state": self.state,
            "progress": round(self.progress, 3), "error": self.error,
        }

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    # ------------------------------------------------------------ check

    def check(self):
        """Ask GitHub for the latest release. Returns True if a newer version exists."""
        if self.state in ("downloading", "installing"):
            return self.available
        self.state, self.error = "checking", ""
        try:
            req = urllib.request.Request(API_URL, headers={
                "Accept": "application/vnd.github+json", "User-Agent": "PhoneDrop-updater"})
            with _open(req, 15) as r:
                rel = json.loads(r.read().decode("utf-8"))
            self.latest = (rel.get("tag_name") or "").lstrip("v") or None
            self.page_url = rel.get("html_url") or self.page_url
            self.asset = None
            for a in rel.get("assets", []):
                if ASSET_RE.match(a.get("name", "")):
                    digest = a.get("digest") or ""
                    self.asset = {
                        "url": a["browser_download_url"], "name": a["name"], "size": a.get("size", 0),
                        "sha256": digest[7:] if digest.startswith("sha256:") else None,
                    }
                    break
            self.state = "idle"
        except Exception as exc:
            self.state, self.error = "idle", "Couldn't check for updates ({})".format(exc)
            self.log("  update check failed: {}".format(exc))
        self.checked_at = time.time()
        self._changed()
        return self.available

    def start_background(self, prompt=True):
        """Check now (after a short delay) and every 12 hours; prompt once per new version."""
        def loop():
            time.sleep(8)
            while True:
                if self.check():
                    self.log("  update available: {} (you have {})".format(self.latest, self.current))
                    if prompt and self.frozen and self.cfg.get("prompted_version") != self.latest:
                        self.cfg["prompted_version"] = self.latest
                        self.save_cfg()
                        self.prompt()
                time.sleep(CHECK_EVERY)
        threading.Thread(target=loop, daemon=True).start()

    # ------------------------------------------------------------ prompt + install

    def prompt(self):
        """Native Windows Yes/No box. Yes = download and install now."""
        if os.name != "nt":
            return
        MB_YESNO, MB_ICONINFO, MB_TOPMOST, MB_SETFOREGROUND, IDYES = 0x4, 0x40, 0x40000, 0x10000, 6
        text = ("PhoneDrop {} is available (you have {}).\n\n"
                "Install it now? PhoneDrop will restart in a few seconds.").format(self.latest, self.current)
        answer = ctypes.windll.user32.MessageBoxW(
            None, text, "PhoneDrop update", MB_YESNO | MB_ICONINFO | MB_TOPMOST | MB_SETFOREGROUND)
        if answer == IDYES:
            self.install_async()

    def install_async(self):
        if not (self.frozen and self.available and self.asset):
            return False
        with self._lock:
            if self.state in ("downloading", "installing"):
                return True
            self.state, self.progress, self.error = "downloading", 0.0, ""
        threading.Thread(target=self._install, daemon=True).start()
        self._changed()
        return True

    def _install(self):
        try:
            path = self._download()
            self.state = "installing"
            self._changed()
            if os.environ.get("PHONEDROP_UPDATE_DRYRUN"):
                self.log("  dry run: would run {}".format(path))
                self.state = "idle"
                return
            # ShellExecute (not subprocess) so Windows shows the admin prompt the installer needs.
            params = "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS"
            rc = ctypes.windll.shell32.ShellExecuteW(None, "open", path, params, None, 1)
            if rc <= 32:
                raise RuntimeError("the installer didn't start (it may have been cancelled)")
            self.log("  installer started; closing PhoneDrop so it can update")
            time.sleep(2)
            if self.quit_app:
                self.quit_app()
            os._exit(0)
        except Exception as exc:
            self.state, self.error = "error", "Update failed: {}".format(exc)
            self.log("  " + self.error)
            self._changed()

    def _download(self):
        a = self.asset
        dest = os.path.join(tempfile.gettempdir(), a["name"])
        req = urllib.request.Request(a["url"], headers={"User-Agent": "PhoneDrop-updater"})
        sha = hashlib.sha256()
        got = 0
        with _open(req, 60) as r, open(dest + ".part", "wb") as out:
            total = int(r.headers.get("Content-Length") or a.get("size") or 0)
            while True:
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                sha.update(chunk)
                got += len(chunk)
                if total:
                    self.progress = got / total
        if a.get("size") and got != a["size"]:
            raise RuntimeError("download was incomplete")
        if a.get("sha256") and sha.hexdigest() != a["sha256"]:
            raise RuntimeError("download didn't match GitHub's checksum")
        os.replace(dest + ".part", dest)
        self.progress = 1.0
        return dest
