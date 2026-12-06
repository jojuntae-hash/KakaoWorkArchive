from datetime import date, datetime
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from .photo_inbox import KAKAO_PHOTO_NAME, MAX_PHOTO_BYTES, PHOTO_TYPES


def viewer_date(title: str, room: str) -> date | None:
    name, separator, day = title.rpartition(" ")
    if not separator or name != room or len(day) != 10:
        return None
    try:
        parsed = date.fromisoformat(day)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == day else None


def process_image_name(pid: int) -> str:
    from ctypes import Structure, WinDLL, WinError, byref, c_size_t, c_void_p, sizeof, wintypes

    class ProcessEntry(Structure):
        _fields_ = [
            ("size", wintypes.DWORD), ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD), ("heap", c_size_t), ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
            ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
            ("name", wintypes.WCHAR * 260),
        ]

    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle == c_void_p(-1).value:
        raise WinError()
    try:
        entry = ProcessEntry()
        entry.size = sizeof(entry)
        if not kernel.Process32FirstW(wintypes.HANDLE(handle), byref(entry)):
            raise WinError()
        while entry.pid != pid:
            if not kernel.Process32NextW(wintypes.HANDLE(handle), byref(entry)):
                raise WinError()
        return entry.name.casefold()
    finally:
        kernel.CloseHandle(handle)


def foreground_save_dialog(owner, pid):
    from win32con import GW_OWNER
    from win32gui import GetClassName, GetForegroundWindow, GetWindow, GetWindowText
    from win32process import GetWindowThreadProcessId

    active = GetForegroundWindow()
    if (active and GetClassName(active) == "#32770"
            and GetWindow(active, GW_OWNER) == owner
            and GetWindowText(active) in ("다른 이름으로 저장", "Save As")
            and GetWindowThreadProcessId(active)[1] == pid):
        return active
    return None


def save_filename_control(dialog):
    return dialog.child_window(auto_id="FileNameControlHost").child_window(
        auto_id="1001", control_type="Edit").wrapper_object()


def download_viewer_range(room, first, last, staging_root, cancelled, archive, *, resume=False):
    """Traverse backwards from the photo the user opened in KakaoTalk."""
    from pywinauto import Desktop
    from pywinauto.keyboard import send_keys
    from win32gui import GetForegroundWindow, GetWindowText
    from win32process import GetWindowThreadProcessId

    viewer = GetForegroundWindow()
    opened_day = viewer_date(GetWindowText(viewer), room) if viewer else None
    if opened_day is None:
        return "앞에 열린 대상 채팅방의 사진 뷰어를 찾지 못했습니다."
    _, pid = GetWindowThreadProcessId(viewer)
    try:
        process = process_image_name(pid)
    except OSError:
        return "카카오톡 실행 파일 확인 권한이 없어 다운로드를 시작하지 못했습니다."
    if process != "kakaotalk.exe" or GetForegroundWindow() != viewer or GetWindowThreadProcessId(viewer)[1] != pid:
        return "카카오톡 사진 뷰어를 확인하지 못했습니다."
    if resume and opened_day < last:
        return f"이어받을 날짜({last})의 마지막 사진이나 더 최신 사진을 먼저 열어 주세요."

    def save_dialog():
        return foreground_save_dialog(viewer, pid)

    def wait_for(check, seconds):
        deadline = monotonic() + seconds
        while not cancelled() and monotonic() < deadline:
            value = check()
            if value:
                return value
            sleep(0.1)
        return None

    seen = set()
    previous_day = None
    desktop = Desktop(backend="uia")
    with TemporaryDirectory(prefix="viewer-", dir=staging_root) as temporary:
        for _ in range(2000):
            if cancelled() or GetForegroundWindow() != viewer:
                return "다운로드를 중단했습니다. 이미 보관된 사진은 유지됩니다."
            day = viewer_date(GetWindowText(viewer), room)
            if day is None or (previous_day is not None and day > previous_day):
                return "사진 날짜의 이동 순서를 확인할 수 없어 중단했습니다."
            if day < first:
                return "시작일 이전 사진에 도달했습니다."
            previous_day = day
            send_keys("^s")
            handle = wait_for(save_dialog, 4)
            if not handle:
                return "카카오톡의 저장 창을 확인하지 못했습니다."
            dialog = desktop.window(handle=handle)
            filename = save_filename_control(dialog)
            name = filename.get_value()
            basename = PureWindowsPath(name)
            match = KAKAO_PHOTO_NAME.fullmatch(basename.stem)
            if (basename.name != name or basename.drive or not match
                    or match[1] != day.strftime("%Y%m%d")
                    or basename.suffix.lower() not in PHOTO_TYPES):
                return "저장 창의 사진 이름과 날짜를 확인하지 못했습니다."
            if cancelled() or save_dialog() != handle:
                return "저장 전에 포커스가 바뀌어 중단했습니다."
            key = (day, name.casefold())
            if key in seen or day > last:
                send_keys("{ESC}")
                if key in seen:
                    return "같은 파일 이름에 다시 도달했습니다. 마지막 위치를 확인하세요."
            else:
                target = Path(temporary) / name
                filename.set_edit_text(str(target))
                if cancelled() or save_dialog() != handle:
                    return "저장 전에 포커스가 바뀌어 중단했습니다."
                dialog.child_window(auto_id="1", control_type="Button").wrapper_object().invoke()

                def written():
                    if GetForegroundWindow() != viewer:
                        return None
                    try:
                        info = target.stat()
                    except FileNotFoundError:
                        return None
                    return info if 0 < info.st_size <= MAX_PHOTO_BYTES else None

                info = wait_for(written, 15)
                if not info:
                    return "다운로드 파일을 확인하지 못했습니다."
                sleep(0.15)
                final = written()
                if not final or (final.st_size, final.st_mtime_ns) != (info.st_size, info.st_mtime_ns):
                    return "다운로드가 끝났는지 확인하지 못했습니다."
                sent = datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
                archive(target, sent, (final.st_ino, final.st_size, final.st_mtime_ns))
                target.unlink()
            seen.add(key)
            if not wait_for(lambda: GetForegroundWindow() == viewer, 2):
                return "사진 뷰어로 돌아오지 못했습니다."
            if cancelled() or GetForegroundWindow() != viewer:
                return "다운로드를 중단했습니다."
            send_keys("{LEFT}", pause=0.2)
    return "한 번에 확인할 수 있는 사진 2,000개에 도달했습니다."
