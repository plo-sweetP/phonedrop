"""The PC -> iPhone outbox: files waiting for the phone to pick up.

Files added from the PC page are copied in. Files added with Explorer's
"Send to -> iPhone (PhoneDrop)" are only referenced (no copy), so big videos
are instant. Everything is sent to the phone byte-for-byte: no recompression.
"""

import json
import os
import secrets
import threading
import time
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".dng"}
VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".avi", ".mkv", ".webm", ".wmv", ".3gp"}
# What the iPhone Photos app can save as-is.
PHOTOS_OK = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".tif", ".tiff", ".dng",
             ".mov", ".mp4", ".m4v", ".3gp"}
CONTENT_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".heic": "image/heic",
    ".heif": "image/heif", ".gif": "image/gif", ".webp": "image/webp", ".tif": "image/tiff",
    ".tiff": "image/tiff", ".bmp": "image/bmp", ".dng": "image/x-adobe-dng",
    ".mov": "video/quicktime", ".mp4": "video/mp4", ".m4v": "video/x-m4v", ".3gp": "video/3gpp",
    ".avi": "video/x-msvideo", ".mkv": "video/x-matroska", ".webm": "video/webm", ".wmv": "video/x-ms-wmv",
}
KEEP_DELIVERED_DAYS = 7
CHUNK = 1024 * 1024


def kind_of(name):
    ext = os.path.splitext(name)[1].lower()
    return "image" if ext in IMAGE_EXTS else "video" if ext in VIDEO_EXTS else "file"


class Outbox:
    def __init__(self, data_dir):
        self.dir = Path(data_dir) / "outbox"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.manifest = self.dir / "outbox.json"
        self.lock = threading.Lock()
        self.items = {}
        if self.manifest.exists():
            try:
                self.items = {i["id"]: i for i in json.loads(self.manifest.read_text(encoding="utf-8"))}
            except (ValueError, KeyError):
                self.items = {}
        self.cleanup()

    # ------------------------------------------------------------ storage

    def _save(self):
        data = sorted(self.items.values(), key=lambda i: i["added"])
        self.manifest.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def _new(self, name, path, size, owned):
        item = {"id": secrets.token_hex(6), "name": name, "path": str(path), "size": size,
                "kind": kind_of(name), "owned": owned, "added": time.time(), "delivered": None}
        self.items[item["id"]] = item
        return item

    def add_path(self, path):
        """Reference a file already on this PC (Explorer 'Send to')."""
        p = Path(path)
        if not p.is_file():
            return None
        with self.lock:
            item = self._new(p.name, p.resolve(), p.stat().st_size, owned=False)
            self._save()
        return item

    def add_stream(self, rfile, length, name):
        """Copy an upload from the PC page into the outbox folder."""
        name = os.path.basename(name).strip() or "file"
        with self.lock:
            item = self._new(name, "", length, owned=True)
        dest = self.dir / "{}_{}".format(item["id"], name)
        try:
            with open(str(dest), "wb") as out:
                remaining = length
                while remaining > 0:
                    chunk = rfile.read(min(CHUNK, remaining))
                    if not chunk:
                        raise IOError("upload interrupted")
                    out.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            with self.lock:
                self.items.pop(item["id"], None)
            if dest.exists():
                dest.unlink()
            raise
        with self.lock:
            item["path"] = str(dest)
            self._save()
        return item

    def remove(self, item_id):
        with self.lock:
            item = self.items.pop(item_id, None)
            if item:
                self._delete_file(item)
                self._save()
        return bool(item)

    def clear_delivered(self):
        with self.lock:
            for item_id in [i for i, it in self.items.items() if it["delivered"]]:
                self._delete_file(self.items.pop(item_id))
            self._save()

    def cleanup(self):
        """Forget items saved more than a week ago, and items whose file is gone."""
        cutoff = time.time() - KEEP_DELIVERED_DAYS * 86400
        with self.lock:
            for item_id, it in list(self.items.items()):
                gone = not Path(it["path"]).is_file()
                if gone or (it["delivered"] and it["delivered"] < cutoff):
                    self._delete_file(self.items.pop(item_id))
            self._save()

    def _delete_file(self, item):
        if item.get("owned") and item.get("path"):
            try:
                os.remove(item["path"])
            except OSError:
                pass

    # ------------------------------------------------------------ queries

    def get(self, item_id):
        return self.items.get(item_id)

    def mark_delivered(self, item_id):
        with self.lock:
            item = self.items.get(item_id)
            if item and not item["delivered"]:
                item["delivered"] = time.time()
                self._save()

    def listing(self):
        return sorted(self.items.values(), key=lambda i: i["added"])

    def pending(self, photos_only=False):
        return [i for i in self.listing() if not i["delivered"]
                and (not photos_only or photos_ok(i["name"]))]

    @staticmethod
    def public(item):
        return {"id": item["id"], "name": item["name"], "size": item["size"], "kind": item["kind"],
                "delivered": bool(item["delivered"]), "photos_ok": photos_ok(item["name"])}


def photos_ok(name):
    return os.path.splitext(name)[1].lower() in PHOTOS_OK


def content_type(name):
    return CONTENT_TYPES.get(os.path.splitext(name)[1].lower(), "application/octet-stream")


def send_file(handler, item, on_complete):
    """Stream an outbox file to the phone (supports Range so Safari can play videos)."""
    path, size = item["path"], os.path.getsize(item["path"])
    start, end = 0, size - 1
    rng = handler.headers.get("Range", "")
    partial = rng.startswith("bytes=") and "," not in rng
    if partial:
        a, _, b = rng[6:].partition("-")
        try:
            if a:
                start = int(a)
                end = min(int(b), size - 1) if b else size - 1
            else:  # suffix range: last N bytes
                start = max(0, size - int(b))
        except ValueError:
            partial = False
            start, end = 0, size - 1
        if partial and (start > end or start >= size):
            handler.send_response(416)
            handler.send_header("Content-Range", "bytes */{}".format(size))
            handler.end_headers()
            return
    from urllib.parse import quote
    handler.send_response(206 if partial else 200)
    handler.send_header("Content-Type", content_type(item["name"]))
    handler.send_header("Content-Length", str(end - start + 1))
    handler.send_header("Accept-Ranges", "bytes")
    handler.send_header("Content-Disposition", "inline; filename*=UTF-8''{}".format(quote(item["name"])))
    handler.send_header("Cache-Control", "no-store")
    if partial:
        handler.send_header("Content-Range", "bytes {}-{}/{}".format(start, end, size))
    handler.end_headers()
    with open(path, "rb") as f:
        f.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            chunk = f.read(min(CHUNK, remaining))
            if not chunk:
                break
            handler.wfile.write(chunk)
            remaining -= len(chunk)
    if remaining == 0 and end == size - 1:
        on_complete()  # the phone got the whole file (or its final part)

