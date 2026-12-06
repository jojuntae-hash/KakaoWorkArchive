import re
from collections import Counter

from .chat_export import read_chat_export
from .photo_inbox import dated_kakao_photos


PHOTO_MARKER = re.compile(r"사진(?: ([1-9]\d*)장)?")


def photo_coverage(export, folder, first, last):
    expected, found, _ = _coverage_counts(export, folder, first, last, by_minute=False)
    return [(day, expected[day], found[day]) for day in sorted(expected.keys() | found.keys())]


def photo_coverage_by_minute(export, folder, first, last):
    expected, found, messages = _coverage_counts(export, folder, first, last, by_minute=True)
    return [(minute, expected[minute], found[minute], messages[minute])
            for minute in sorted(expected.keys() | found.keys())]


def _coverage_counts(export, folder, first, last, *, by_minute):
    def key(sent):
        return sent.replace(second=0, microsecond=0, tzinfo=None) if by_minute else sent.date()

    expected = Counter()
    messages = Counter()
    for sent, _, body in read_chat_export(export):
        if first <= sent.date() <= last:
            marker = PHOTO_MARKER.fullmatch("\n".join(body).strip())
            if marker:
                expected[key(sent)] += int(marker[1] or 1)
                messages[key(sent)] += 1
    found = Counter(key(sent) for _, sent, _ in dated_kakao_photos(folder, first, last))
    return expected, found, messages
