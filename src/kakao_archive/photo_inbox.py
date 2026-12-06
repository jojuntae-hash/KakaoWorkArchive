import stat
import re
from datetime import datetime
from pathlib import Path


PHOTO_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
MAX_PHOTO_BYTES = 20 * 1024 * 1024
KAKAO_PHOTO_NAME = re.compile(r"KakaoTalk_(\d{8})_(\d{6})\d{3}(?:_\d+)?", re.IGNORECASE)


def dated_kakao_photos(folder, first, last):
    photos = []
    for path in folder.iterdir():
        match = KAKAO_PHOTO_NAME.fullmatch(path.stem)
        if not match or path.suffix.lower() not in PHOTO_TYPES:
            continue
        try:
            sent = datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
            info = path.lstat()
        except (ValueError, FileNotFoundError):
            continue
        if (first <= sent.date() <= last and stat.S_ISREG(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & 0x400
                and 0 < info.st_size <= MAX_PHOTO_BYTES):
            photos.append((path, sent, (info.st_ino, info.st_size, info.st_mtime_ns)))
    return sorted(photos, key=lambda item: (item[1], item[0].name))


class PhotoInbox:
    """Track new or updated photos once two consecutive polls see the same file."""

    def __init__(self, folder: Path):
        self.folder = folder.resolve(strict=True)
        self.handled = self.snapshot()
        self.previous = {}

    def snapshot(self):
        files = {}
        for path in self.folder.iterdir():
            if path.suffix.lower() not in PHOTO_TYPES:
                continue
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                continue
            if 0 < info.st_size <= MAX_PHOTO_BYTES:
                files[path] = (info.st_ino, info.st_size, info.st_mtime_ns)
        return files

    def next_photo(self):
        current = self.snapshot()
        self.handled = {path: signature for path, signature in self.handled.items() if path in current}
        ready = [
            path for path, signature in current.items()
            if self.handled.get(path) != signature and self.previous.get(path) == signature
        ]
        self.previous = current
        if not ready:
            return None
        path = min(ready, key=lambda item: (current[item][2], item.name))
        self.handled[path] = current[path]
        return path, current[path]
