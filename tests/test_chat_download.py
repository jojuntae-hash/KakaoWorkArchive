import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from kakao_archive import analysis, app, chat_download
from kakao_archive.chat_export import pending_chat_analysis
from kakao_archive.storage import ArchiveRepository


def test_repeat_schedule_restores_and_waits_for_photo_jobs(tmp_path):
    from PySide6.QtCore import QSettings

    path = str(tmp_path / "schedule.ini")
    settings = QSettings(path, QSettings.Format.IniFormat)
    settings.setValue("chat_repeat", '["room", "2026-12-04", "9999-12-31", 15]')
    settings.sync()
    started = []
    inactive = SimpleNamespace(isActive=lambda: False)
    host = SimpleNamespace(
        queue_settings=QSettings(path, QSettings.Format.IniFormat),
        chat_repeat_timer=SimpleNamespace(stop=lambda: None, start=started.append),
        chat_capture_timer=inactive, viewer_timer=inactive, drawer_timer=inactive,
        chat_capture_job=None, viewer_job=object(), analysis_job=None, chat_batch=None,
        start_chat_capture=lambda: started.append(host.chat_capture_scope),
    )
    app.MainWindow.restore_chat_repeat(host)
    app.MainWindow.repeat_chat_capture(host)
    assert started == [900000]
    host.viewer_job = None
    app.MainWindow.repeat_chat_capture(host)
    assert started == [900000, ("room", date(2026, 12, 4), date.max)]


def test_chat_download_feeds_analysis_and_reimport_is_idempotent(tmp_path, monkeypatch):
    repo = ArchiveRepository(tmp_path / "archive.db")
    state = {"active": 1}
    day = date(2026, 12, 5)
    export = (
        "--------------- 2026년 12월 4일 금요일 ---------------\n"
        "[테스트] [오전 9:00] 범위 밖\n"
        "--------------- 2026년 12월 5일 토요일 ---------------\n"
        "[테스트] [오전 9:00] 샘플 작업 보고\n"
    )

    def send_keys(key):
        assert key == "^s"
        state["active"] = 2

    def save():
        Path(state["target"]).write_text(export, encoding="utf-8-sig")
        state["active"] = 1

    dialog = SimpleNamespace()
    dialog.child_window = lambda **_: dialog
    dialog.wrapper_object = lambda: dialog
    dialog.get_value = lambda: "KakaoTalk_sample.txt"
    dialog.set_edit_text = lambda path: state.update(target=path)
    dialog.invoke = save
    monkeypatch.setitem(sys.modules, "pywinauto", SimpleNamespace(
        Desktop=lambda **_: SimpleNamespace(window=lambda **_: dialog),
    ))
    monkeypatch.setitem(sys.modules, "pywinauto.keyboard", SimpleNamespace(send_keys=send_keys))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        GetForegroundWindow=lambda: state["active"],
        GetWindowText=lambda handle: "샘플 방" if handle == 1 else "다른 창",
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda _: (1, 9)))
    monkeypatch.setattr(chat_download, "process_image_name", lambda _: "kakaotalk.exe")
    monkeypatch.setattr(chat_download, "foreground_save_dialog",
                        lambda *_: 2 if state["active"] == 2 else None)
    monkeypatch.setattr(chat_download, "sleep", lambda _: None)
    monkeypatch.setattr(chat_download, "dismiss_export_result", lambda *_: None)

    assert chat_download.download_chat_export(repo, tmp_path, "샘플 방", day, day) == (1, 0)
    state["active"] = 3

    def activate(room):
        assert room == "샘플 방"
        state["active"] = 1
        return 1

    monkeypatch.setattr(chat_download, "activate_chat", activate)
    assert chat_download.download_chat_export(repo, tmp_path, "샘플 방", day, day) == (0, 1)
    pending = pending_chat_analysis(repo, "샘플 방", day, day)
    assert [row["content"] for row in pending] == ["샘플 작업 보고"]

    result = analysis.AnalysisResult(
        summary="작업 보고", category="기타", evidence=["샘플 작업 보고"], confidence=80, needs_review=[],
    )
    api = MagicMock()
    api.return_value.__enter__.return_value.responses.parse.return_value = SimpleNamespace(
        status="completed", output_parsed=result,
    )
    monkeypatch.setattr(analysis, "OpenAI", api)
    monkeypatch.setattr(app, "credentials", lambda: SimpleNamespace(get_password=lambda *_: "fixture"))
    job = app.AnalysisJob(pending[0], None, "OpenAI", automatic=True)
    host = SimpleNamespace(repo=repo, analysis_job=job, status=SimpleNamespace(setText=lambda _: None))
    job.succeeded.connect(lambda item_id, data: app.MainWindow.save_analysis(host, item_id, data))
    job.run()
    assert analysis.AnalysisResult.model_validate_json(repo.get_analysis(pending[0]["id"])) == result
    assert not pending_chat_analysis(repo, "샘플 방", day, day)
