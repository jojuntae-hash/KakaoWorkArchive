from datetime import date, datetime

from kakao_archive.chat_export import import_chat_export, pending_chat_analysis
from kakao_archive.storage import ArchiveRepository
from kakao_archive.photo_coverage import photo_coverage, photo_coverage_by_minute


def test_import_date_range_and_resume(tmp_path):
    source = tmp_path / "chat.txt"
    source.write_text(
        "--------------- 2026년 12월 4일 금요일 ---------------\n"
        "[샘플] [오후 9:05] 이전 날짜\n"
        "--------------- 2026년 12월 5일 토요일 ---------------\n"
        "[샘플] [오전 12:01] 첫 줄\n둘째 줄\n"
        "[샘플] [오전 12:01] 첫 줄\n둘째 줄\n",
        encoding="utf-8-sig",
    )
    db = tmp_path / "archive.db"
    target = date(2026, 12, 5)
    assert import_chat_export(ArchiveRepository(db), source, ".", target, target) == (2, 0)
    source.write_text(source.read_text(encoding="utf-8-sig") + "[샘플] [오후 1:21] 새 메시지\n",
                      encoding="utf-8-sig")
    repo = ArchiveRepository(db)
    assert import_chat_export(repo, source, ".", target, target) == (1, 2)
    assert [row["content"] for row in repo.recent()] == ["새 메시지", "첫 줄\n둘째 줄", "첫 줄\n둘째 줄"]
    assert repo.recent()[-1]["created_at"] == "2026-12-04 15:01:00"
    assert import_chat_export(repo, source, "다른 방", target, target) == (3, 0)
    pending = pending_chat_analysis(repo, ".", target, target)
    assert [row["content"] for row in pending] == ["첫 줄\n둘째 줄", "첫 줄\n둘째 줄", "새 메시지"]
    repo.save_analysis(pending[0]["id"], "{}")
    assert [row["id"] for row in pending_chat_analysis(ArchiveRepository(db), ".", target, target)] == [
        row["id"] for row in pending[1:]
    ]


def test_photo_coverage_separates_photo_markers_and_saved_dates(tmp_path):
    source = tmp_path / "chat.txt"
    source.write_text(
        "--------------- 2026년 12월 5일 토요일 ---------------\n"
        "[샘플] [오전 9:00] 사진 10장\n[샘플] [오전 9:01] 사진\n"
        "[샘플] [오전 9:02] 사진 보고 주세요\n",
        encoding="utf-8",
    )
    (tmp_path / "KakaoTalk_20261205_090000000_02.jpg").write_bytes(b"x")
    (tmp_path / "KakaoTalk_20261206_090000000.jpg").write_bytes(b"x")
    assert photo_coverage(source, tmp_path, date(2026, 12, 5), date(2026, 12, 6)) == [
        (date(2026, 12, 5), 11, 1), (date(2026, 12, 6), 0, 1)
    ]
    assert photo_coverage_by_minute(source, tmp_path, date(2026, 12, 5), date(2026, 12, 5)) == [
        (datetime(2026, 12, 5, 9, 0), 10, 1, 1), (datetime(2026, 12, 5, 9, 1), 1, 0, 1)
    ]
