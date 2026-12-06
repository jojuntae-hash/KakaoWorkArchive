import re
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from contextlib import closing
from sqlite3 import Row


DAY = re.compile(r"^-+\s*(\d{4})년 (\d{1,2})월 (\d{1,2})일 .*?-+$")
MESSAGE = re.compile(r"^\[(.+?)\] \[(오전|오후) (\d{1,2}):(\d{2})\] ?(.*)$")
KST = timezone(timedelta(hours=9))
MEDIA_MARKER = re.compile(r"(?:사진(?: \d+장)?|동영상|이모티콘)")


def pending_chat_analysis(repo, room, first, last):
    start = datetime.combine(first, time.min, KST).astimezone(timezone.utc)
    end = datetime.combine(last + timedelta(days=1), time.min, KST).astimezone(timezone.utc)
    with closing(repo.connect()) as db:
        db.row_factory = Row
        candidates = db.execute(
            """SELECT a.id, a.title, a.content FROM archive_items AS a
               WHERE a.source = 'kakao_export' AND a.created_at >= ? AND a.created_at < ?
                 AND substr(a.title, 1, instr(a.title, '] ')) = ?
                 AND NOT EXISTS (SELECT 1 FROM item_analyses WHERE item_id = a.id)
               ORDER BY a.created_at, a.id""",
            (start.strftime("%Y-%m-%d %H:%M:%S"), end.strftime("%Y-%m-%d %H:%M:%S"), f"[{room}]"),
        )
        return [row for row in candidates
                if row["content"].strip() and not MEDIA_MARKER.fullmatch(row["content"].strip())]


def read_chat_export(path):
    with path.open("rb") as file:
        raw = file.read(32 * 1024 * 1024 + 1)
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("내보내기 파일은 최대 32 MiB까지 지원합니다.")
    source = raw.decode("utf-8-sig")
    day = None
    current = None
    for line in source.splitlines():
        if match := DAY.fullmatch(line):
            if current:
                yield current
                current = None
            day = date(*map(int, match.groups()))
        elif day and (match := MESSAGE.fullmatch(line)):
            if current:
                yield current
            author, period, hour, minute, body = match.groups()
            hour = int(hour) % 12 + (12 if period == "오후" else 0)
            current = (datetime.combine(day, time(hour, int(minute)), KST), author, [body])
        elif current:
            current[2].append(line)
    if current:
        yield current


def import_chat_export(repo, path, room, first, last):
    counts = Counter()
    saved = skipped = 0
    with closing(repo.connect()) as db, db:
        for sent, author, lines in read_chat_export(path):
            if not first <= sent.date() <= last:
                continue
            body = "\n".join(lines).rstrip("\n")
            key = json.dumps([room, sent.isoformat(), author, body], ensure_ascii=False)
            counts[key] += 1
            fingerprint = "kakao-export:" + sha256(f"{key}:{counts[key]}".encode()).hexdigest()
            result = db.execute(
                """INSERT INTO archive_items
                   (source,title,content,evidence_status,source_fingerprint,created_at)
                   VALUES (?,?,?,'needs_review',?,?) ON CONFLICT(source_fingerprint) DO NOTHING""",
                ("kakao_export", f"[{room}] {author}", body, fingerprint,
                 sent.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
            )
            saved += result.rowcount
            skipped += 1 - result.rowcount
    return saved, skipped
