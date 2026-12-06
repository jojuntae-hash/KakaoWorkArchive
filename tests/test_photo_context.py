from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

from kakao_archive import analysis, app
from kakao_archive.chat_export import import_chat_export
from kakao_archive.storage import ArchiveRepository


def test_photo_context_analysis_tags_and_search(tmp_path, monkeypatch):
    repo = ArchiveRepository(tmp_path / "archive.db")
    text = tmp_path / "messages.txt"
    text.write_text(
        "--------------- 2026년 12월 5일 토요일 ---------------\n"
        "[예제] [오전 8:58] 배관 교체 자재가 도착했습니다.\n"
        "[예제] [오전 9:00] 사진\n"
        "[예제] [오전 9:21] 범위를 벗어난 메모\n", encoding="utf-8",
    )
    day = date(2026, 12, 5)
    import_chat_export(repo, text, "작업 방", day, day)
    text.write_text("--------------- 2026년 12월 5일 토요일 ---------------\n"
                    "[예제] [오전 9:00] 다른 방 메모\n", encoding="utf-8")
    import_chat_export(repo, text, "다른 방", day, day)
    photo = tmp_path / "KakaoTalk_20261205_090000000.jpg"
    photo.write_bytes(b"\xff\xd8\xffsample")
    item = repo.import_attachment_record(photo, created_at="2026-12-05 00:00:00")
    repo.link_photo_context(item["id"], "작업 방", "2026-12-05 00:00:00")
    context = app.MainWindow.photo_context_text(SimpleNamespace(repo=repo), item["id"])
    assert context == "12-05 08:58  배관 교체 자재가 도착했습니다."
    assert [row["id"] for row in repo.search("교체", "", 10, photos=True, day="2026-12-05")] == [item["id"]]
    assert not repo.search("다른 방 메모", "", 10, photos=True)
    assert not repo.search("", "", 10, photos=True, day="2026-12-04")

    result = analysis.PhotoAnalysisResult(
        summary="대화에서 교체 작업용 자재 입고가 확인됨", category="자재·입고",
        evidence=[], confidence=80, needs_review=[], tags=["배관", "교체 작업", "배관"],
        relationship="교체 공정에 필요한 자재의 도착 보고를 뒷받침하는 사진입니다.",
        conversation_evidence=["배관 교체 자재가 도착했습니다.", "만들어낸 근거"],
    )
    api = MagicMock()
    request = api.return_value.__enter__.return_value.chat.completions.create
    request.return_value = SimpleNamespace(choices=[
        SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=result.model_dump_json())),
    ])
    monkeypatch.setattr(analysis, "OpenAI", api)
    received = analysis.analyze_photo("fixture", photo, context=context)
    assert context in request.call_args.kwargs["messages"][1]["content"][0]["text"]
    assert received.relationship == result.relationship
    assert received.conversation_evidence == ["배관 교체 자재가 도착했습니다."]
    repo.set_tags(item["id"], ["수동 태그"])
    repo.save_analysis(item["id"], received.model_dump_json(), tags=received.archive_tags())
    assert repo.tags(item["id"]) == ["교체 작업", "배관", "수동 태그", "자재·입고"]
    assert repo.search("자재 입고", "", 10, mode="analysis")[0]["id"] == item["id"]
    assert repo.search("", "", 10, photos=True, tag="배관")[0]["id"] == item["id"]
