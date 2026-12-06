import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from openai import APIConnectionError, APITimeoutError, AuthenticationError, PermissionDeniedError, RateLimitError

from kakao_archive import analysis, app
from kakao_archive.models import ArchiveItem, EvidenceStatus
from kakao_archive.photo_inbox import PhotoInbox, dated_kakao_photos
from kakao_archive.storage import ArchiveRepository


def test_analysis_transmits_text_and_preserves_archive(tmp_path, monkeypatch):
    db = tmp_path / "archive.db"
    repo = ArchiveRepository(db)
    item_id = repo.add(ArchiveItem("manual", "현장", "샘플 본문", EvidenceStatus.FACT, "private.pdf"))
    mock = MagicMock()
    monkeypatch.setattr(analysis, "OpenAI", mock)
    parse = mock.return_value.__enter__.return_value.responses.parse
    result = analysis.AnalysisResult(
        summary="샘플 요약", category="기타", evidence=["본문"], confidence=80, needs_review=[]
    )
    parse.return_value = SimpleNamespace(status="completed", output_parsed=result)
    gui_item = repo.recent()[0]
    repo.save_analysis(item_id, analysis.analyze_text("sample", gui_item["title"], gui_item["content"]).model_dump_json())
    request = parse.call_args.kwargs
    assert json.loads(request["input"]) == {"title": "현장", "content": "샘플 본문"}
    assert request["store"] is False
    reopened = ArchiveRepository(db)
    assert analysis.AnalysisResult.model_validate_json(reopened.get_analysis(item_id)) == result
    assert dict(reopened.recent()[0]) == dict(gui_item)
    result.evidence = ["없는 근거"]
    with pytest.raises(ValueError, match="일치하지 않는 근거"):
        analysis.analyze_text("sample", "현장", "샘플 본문")


@pytest.mark.parametrize(("error_type", "status", "expected"), [
    (AuthenticationError, 401, "인증"),
    (PermissionDeniedError, 403, "권한"),
    (RateLimitError, 429, "한도"),
    (APITimeoutError, None, "초과"),
    (APIConnectionError, None, "연결"),
])
def test_job_reports_safe_error_and_keeps_saved_result(tmp_path, monkeypatch, error_type, status, expected):
    repo = ArchiveRepository(tmp_path / "archive.db")
    item_id = repo.add(ArchiveItem("manual", "현장", "본문", EvidenceStatus.FACT))
    repo.save_analysis(item_id, '{"summary":"이전 결과"}')
    request = SimpleNamespace(headers={})
    if status is None:
        error = error_type(request=request)
    else:
        response = SimpleNamespace(status_code=status, request=request, headers={}, history=(), next_request=None)
        error = error_type("private error", response=response, body=None)

    def fail(*_):
        raise error

    monkeypatch.setattr(app, "credentials", lambda: SimpleNamespace(get_password=lambda *_: "sample"))
    monkeypatch.setattr(app, "analyze_text", fail)
    job = app.AnalysisJob(repo.recent()[0], None)
    messages = []
    job.failed.connect(messages.append)
    job.succeeded.connect(repo.save_analysis)
    job.run()
    assert len(messages) == 1
    assert expected in messages[0]
    assert "private error" not in messages[0]
    assert repo.get_analysis(item_id) == '{"summary":"이전 결과"}'


@pytest.mark.parametrize(("provider", "host", "method"), [
    ("Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "parse"),
    ("DeepSeek", "https://api.deepseek.com", "create"),
])
def test_other_providers_share_input_and_validation(monkeypatch, provider, host, method):
    mock = MagicMock()
    monkeypatch.setattr(analysis, "OpenAI", mock)
    api = getattr(mock.return_value.__enter__.return_value.chat.completions, method)
    result = analysis.AnalysisResult(
        summary="샘플 요약", category="기타", evidence=["본문"], confidence=80, needs_review=[]
    )
    choice = SimpleNamespace(
        finish_reason="stop", message=SimpleNamespace(parsed=result, content=result.model_dump_json())
    )
    api.return_value = SimpleNamespace(choices=[choice])
    assert analysis.analyze_text("test-key", "현장", "본문", provider) == result
    assert mock.call_args.kwargs["base_url"] == host
    assert mock.call_args.kwargs["api_key"] == "test-key"
    messages = api.call_args.kwargs["messages"]
    assert messages[0]["content"].startswith(analysis.INSTRUCTIONS)
    assert json.loads(messages[1]["content"]) == {"title": "현장", "content": "본문"}
    result.category = "미지원 분류"
    choice.message.content = result.model_dump_json()
    with pytest.raises(ValueError, match="공통 기준"):
        analysis.analyze_text("test-key", "현장", "본문", provider)


def test_photo_inbox_archives_new_photo_and_sends_only_image(tmp_path, monkeypatch):
    inbox = tmp_path / "incoming"
    inbox.mkdir()
    old = inbox / "existing.jpg"
    old.write_bytes(b"old")
    watcher = PhotoInbox(inbox)
    new = inbox / "new.jpg"
    photo_bytes = b"\xff\xd8\xffsample"
    new.write_bytes(photo_bytes)
    assert watcher.next_photo() is None
    path, signature = watcher.next_photo()
    assert path == new
    repo = ArchiveRepository(tmp_path / "data" / "archive.db")
    item = repo.import_attachment_record(path, expected=signature)
    assert watcher.next_photo() is None
    assert not repo.import_attachment(new)
    mock = MagicMock()
    monkeypatch.setattr(analysis, "OpenAI", mock)
    create = mock.return_value.__enter__.return_value.chat.completions.create
    result = analysis.AnalysisResult(
        summary="샘플", category="기타", evidence=[], confidence=80, needs_review=[]
    )
    create.return_value = SimpleNamespace(choices=[
        SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=result.model_dump_json()))
    ])
    from pathlib import Path
    stored_photo = Path(item["original_path"])
    assert stored_photo.read_bytes() == photo_bytes
    scanned = analysis.analyze_photo("test-key", stored_photo)
    repo.save_analysis(item["id"], scanned.model_dump_json())
    assert analysis.PhotoAnalysisResult.model_validate_json(repo.get_analysis(item["id"])).summary == result.summary
    assert "data:image/jpeg;base64," in str(create.call_args.kwargs["messages"])
    assert "new.jpg" not in str(create.call_args.kwargs["messages"])


def test_dated_photos_reuse_saved_records(tmp_path):
    from datetime import date

    folder = tmp_path / "incoming"
    folder.mkdir()
    for filename, data in (
        ("KakaoTalk_20261205_093812123.jpg", b"older"),
        ("KakaoTalk_20261206_093812123_02.JPG", b"selected"),
        ("renamed.jpg", b"renamed"),
    ):
        (folder / filename).write_bytes(data)
    day = date(2026, 12, 6)
    [(path, sent, signature)] = dated_kakao_photos(folder, day, day)
    assert sent.date() == day
    assert path.name.endswith("_02.JPG")
    db = tmp_path / "archive.db"
    first = ArchiveRepository(db).import_attachment_record(path, expected=signature, return_existing=True)
    repo = ArchiveRepository(db)
    repo.save_analysis(first["id"], "{}")
    second = repo.import_attachment_record(path, expected=signature, return_existing=True)
    assert first == second
    assert repo.get_analysis(second["id"]) == "{}"
    extra = repo.add(ArchiveItem("manual", "다른 사진", "", EvidenceStatus.FACT, "other.jpg"))
    assert repo.pending_photo_records([first["id"], extra]) == [
        {"id": extra, "title": "다른 사진", "content": "", "original_path": "other.jpg"}
    ]
    assert len(repo.recent()) == 2
