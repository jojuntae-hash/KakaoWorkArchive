from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from .chat_export import import_chat_export
from .viewer_download import foreground_save_dialog, process_image_name, save_filename_control


def activate_chat(room):
    from pywintypes import error
    from win32con import SW_RESTORE
    from win32gui import (EnumWindows, GetWindowText, IsIconic, IsWindowVisible,
                          SetForegroundWindow, ShowWindow)
    from win32process import GetWindowThreadProcessId

    candidates = []

    def collect(handle, _):
        if IsWindowVisible(handle) and GetWindowText(handle) == room:
            try:
                if process_image_name(GetWindowThreadProcessId(handle)[1]) == "kakaotalk.exe":
                    candidates.append(handle)
            except OSError:
                return

    EnumWindows(collect, None)
    if len(candidates) != 1:
        return None
    handle = candidates[0]
    if IsIconic(handle):
        ShowWindow(handle, SW_RESTORE)
    try:
        SetForegroundWindow(handle)
    except error:
        return None
    return handle


def dismiss_export_result(chat, pid, save_handle):
    from win32con import GW_OWNER, WM_CLOSE
    from win32gui import (GetForegroundWindow, GetWindow, GetWindowText, IsWindowEnabled,
                          PostMessage)
    from win32process import GetWindowThreadProcessId

    active = GetForegroundWindow()
    # KakaoTalk may render the caption itself. Only close the modal created
    # by the completed export, never the chat or the system save dialog.
    if (active and active not in (chat, save_handle) and not IsWindowEnabled(chat)
            and GetWindow(active, GW_OWNER) == chat
            and GetWindowThreadProcessId(active)[1] == pid
            and GetWindowText(active) in ("", "대화 내보내기")):
        PostMessage(active, WM_CLOSE, 0, 0)


def download_chat_export(repo, staging_root, room, first, last):
    from pywinauto import Desktop
    from pywinauto.keyboard import send_keys
    from win32gui import GetForegroundWindow, GetWindowText
    from win32process import GetWindowThreadProcessId

    chat = GetForegroundWindow()
    if not chat or GetWindowText(chat) != room:
        chat = activate_chat(room)
        if chat is None:
            raise ValueError("입력한 이름의 카카오톡 채팅방을 앞에 두세요.")
        deadline = monotonic() + 2
        while GetForegroundWindow() != chat and monotonic() < deadline:
            sleep(0.1)
    _, pid = GetWindowThreadProcessId(chat)
    if (process_image_name(pid) != "kakaotalk.exe" or GetForegroundWindow() != chat
            or GetWindowText(chat) != room):
        raise ValueError("카카오톡 채팅방을 확인하지 못했습니다.")
    send_keys("^s")
    deadline = monotonic() + 5
    handle = foreground_save_dialog(chat, pid)
    while not handle and monotonic() < deadline:
        sleep(0.1)
        handle = foreground_save_dialog(chat, pid)
        if not handle and GetForegroundWindow() != chat:
            handle = foreground_save_dialog(chat, pid)
            if not handle:
                raise ValueError("다른 창이 열려 대화 내보내기를 중단했습니다.")
    if not handle:
        raise ValueError("카카오톡의 TXT 저장 창을 확인하지 못했습니다.")
    dialog = Desktop(backend="uia").window(handle=handle)
    filename = save_filename_control(dialog)
    proposed = PureWindowsPath(filename.get_value())
    if proposed.suffix.lower() != ".txt" or not proposed.name.startswith("KakaoTalk_"):
        raise ValueError("카카오톡이 제안한 TXT 파일 이름을 확인하지 못했습니다.")
    with TemporaryDirectory(prefix="chat-export-", dir=staging_root) as temporary:
        target = Path(temporary) / "chat.txt"
        if foreground_save_dialog(chat, pid) != handle:
            raise ValueError("저장 전에 포커스가 바뀌어 중단했습니다.")
        filename.set_edit_text(str(target))
        if foreground_save_dialog(chat, pid) != handle:
            raise ValueError("저장 전에 포커스가 바뀌어 중단했습니다.")
        dialog.child_window(auto_id="1", control_type="Button").wrapper_object().invoke()
        deadline = monotonic() + 30
        previous = None
        while monotonic() < deadline:
            if target.is_file():
                info = target.stat()
                signature = (info.st_size, info.st_mtime_ns)
                if info.st_size and signature == previous and not foreground_save_dialog(chat, pid):
                    result = import_chat_export(repo, target, room, first, last)
                    dismiss_export_result(chat, pid, handle)
                    return result
                previous = signature
            sleep(0.25)
    raise ValueError("내보낸 대화 파일의 저장을 확인하지 못했습니다.")
