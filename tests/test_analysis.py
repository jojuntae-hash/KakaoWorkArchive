import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from openai import APIConnectionError, APITimeoutError, AuthenticationError, PermissionDeniedError, RateLimitError

from kakao_archive import analysis, app
from kakao_archive.models import ArchiveItem, EvidenceStatus
from kakao_archive.storage import ArchiveRepository


def test_analysis_transmits_text_and_preserves_archive(tmp_path, monkeypatch):
    db = tmp_path / "archive.db"
    repo = ArchiveRepository(db)
    item_id = repo.add(ArchiveItem("manual", "현장", "샘플 본문", EvidenceStatus.FACT, "private.pdf"))
    mock = MagicMock()
    monkeypatch.setattr(analysis, "OpenAI", mock)
    parse = mock.return_value.__enter__.return_value.responses.parse
    result = analysis.AnalysisResult(
        summary="샘플 요약", category="메모", evidence=["본문"], confidence=80, needs_review=[]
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
