import sys
import shutil
import sqlite3
import json
from collections import deque
from contextlib import suppress
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from zipfile import BadZipFile

from PySide6.QtCore import QSize, QSettings, QStandardPaths, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QRadioButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit,
                               QSpinBox, QAbstractItemView, QStackedWidget, QHeaderView, QSizePolicy, QSplitter)
from PySide6.QtWidgets import QCheckBox, QListWidget, QListWidgetItem, QScrollArea, QToolButton

from .kakao_probe import expand_drawer_selection, probe
from .models import ArchiveItem, EvidenceStatus
from .storage import ArchiveRepository, new_attachment_folder
from .analysis import ACCOUNT, CATEGORIES, PROVIDERS, SERVICE, PhotoAnalysisResult, analyze_photo, analyze_text, credentials, failure_message
from .photo_inbox import KAKAO_PHOTO_NAME, PHOTO_TYPES, PhotoInbox, dated_kakao_photos
from .photo_coverage import photo_coverage_by_minute
from .chat_export import KST, MEDIA_MARKER, import_chat_export, pending_chat_analysis, read_chat_export
from .chat_download import download_chat_export
from .backup import restore_backup, write_backup
from .viewer_download import download_viewer_range


STYLE = """
QComboBox { combobox-popup: 0; }
QComboBox QAbstractItemView {
    background-color:#FFFFFF; color:#243746;
    selection-background-color:#DCE8F0; selection-color:#172338;
    border:1px solid #9CAEB9; outline:0;
}
QComboBox QAbstractItemView::item { color:#243746; padding:6px 8px; }
QComboBox QAbstractItemView::item:selected { background:#DCE8F0; color:#172338; }
QWidget#archiveRoot { background:#F4F8FA; }
QLabel#sectionCount, QLabel#detailMeta { color:#52647A; }
QToolButton#navGroup { color:#AAB9D2; padding:8px 9px; font-weight:700; text-align:left; border:0; }
QToolButton#navGroup:hover { background:#20495B; color:white; border-radius:6px; }
QScrollArea#navScroll, QWidget#navContent { background:transparent; border:0; }
QFrame#workspacePanel { background:white; border:1px solid #DFE7ED; border-radius:12px; }
QLabel#panelHeading { color:#172338; font-weight:700; }
QLabel#photoPreview { color:#42586A; background:#F1F4FA; border:1px solid #DFE7ED; border-radius:7px; padding:4px; }
QWidget#archiveWorkspace QLineEdit, QWidget#archiveWorkspace QComboBox {
    background:white; color:#243746; border:1px solid #BAC6D5; border-radius:7px; padding:8px;
}
QWidget#archiveWorkspace QLineEdit:focus, QWidget#archiveWorkspace QComboBox:focus { border:1px solid #1E8084; }
QPlainTextEdit#previewBody { background:#F6F8FC; color:#243746; border:1px solid #DFE7ED; border-radius:8px; padding:10px; }
QSplitter::handle { background:transparent; }
QLabel#archiveStatus { color:#344B5D; background:#EEF3F6; border-radius:7px; padding:8px 12px; }
QLabel#emptyTitle { color:#243746; font-weight:700; }
QLabel#emptyHint { color:#42586A; }
QDialog#apiSettings { background:#F4F8FA; color:#243746; }
QDialog#apiSettings QLabel { color:#243746; }
QDialog#apiSettings QLineEdit, QDialog#apiSettings QComboBox {
    color:#243746; background:white; border:1px solid #9CAEB9; border-radius:5px; padding:6px;
}
QDialog#apiSettings QPushButton { color:#243746; background:white; border:1px solid #9CAEB9; border-radius:5px; padding:6px 10px; }
QDialog#apiSettings QPushButton:disabled { color:#5C6A75; background:#E4EAF0; }
QFrame#emptyState { background:white; border:1px solid #DFE7ED; border-radius:10px; }
QFrame#sidebar { background:#152D3D; border:none; }
QLabel#brand { color:white; font-size:17px; font-weight:700; padding:18px 9px; }
QPushButton#nav { color:#CBD5E1; text-align:left; padding:12px 18px; border:0; border-radius:8px; }
QPushButton#nav:hover { background:#20495B; color:white; }
QPushButton#nav:checked { background:#1E8084; color:white; font-weight:600; }
QLabel#heading { font-size:24px; font-weight:700; color:#20495B; }
QPushButton#primary { background:#1E8084; color:white; border:0; border-radius:7px; padding:11px 18px; font-weight:600; }
QPushButton#primary:hover { background:#176B70; }
QPushButton#secondary { background:white; color:#243746; padding:10px 14px; border:1px solid #9CAEB9; border-radius:7px; }
QPushButton#secondary:hover { background:#EDF3F7; }
QPushButton#secondary:disabled, QPushButton#primary:disabled { background:#E8ECF3; color:#52647A; }
QTableWidget { background:white; color:#243746; selection-background-color:#DCE8F0; selection-color:#243746; border:1px solid #DFE7ED; border-radius:9px; gridline-color:#EDF2F5; }
QTableWidget::item { padding:0 8px; }
QListWidget#photoGallery { background:#F6F8FC; color:#344B5D; border:1px solid #DFE7ED; border-radius:8px; }
QListWidget#photoGallery::item:selected { background:#DCE8F0; color:#172338; border-radius:5px; }
QWidget#archiveWorkspace QLineEdit#dateFilter { padding:7px 5px; }
QHeaderView::section { background:#EDF3F7; color:#344B5D; padding:9px; border:0; border-bottom:1px solid #DFE7ED; }
"""

THEMES = {
    "QUIET DESK": ("#F1F4FA", "#18233A", "#5145AD", "#DFE6F0"),
    "GRID ERP": ("#F2F4F6", "#26323C", "#354655", "#DCE1E6"),
    "COLOR BLOCK": ("#F3EFDF", "#FFDC39", "#2855E7", "#242424"),
    "기존 디자인": ("#F4F8FA", "#152D3D", "#1E8084", "#DFE7ED"),
}
STATUS = dict(zip(EvidenceStatus, ("사실", "추정", "확인 필요")))
PHOTO_PAGE_SIZE = 50
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif", ".tif", ".tiff"}


class AnalysisJob(QThread):
    succeeded = Signal(int, str)
    failed = Signal(str)

    def __init__(self, item, parent, provider=ACCOUNT, *, photo=None, automatic=False, context=""):
        super().__init__(parent)
        self.item_id = item["id"]
        self.title = item["title"]
        self.content = item["content"]
        self.provider = provider
        self.photo = photo
        self.automatic = automatic
        self.context = context

    def run(self):
        try:
            key = credentials().get_password(SERVICE, self.provider)
            if not key:
                raise ValueError("API 키가 없습니다.")
            result = (analyze_photo(key, self.photo, context=self.context) if self.photo
                      else analyze_text(key, self.title, self.content, self.provider))
        except Exception as exc:
            self.failed.emit(failure_message(exc, self.provider))
        else:
            self.succeeded.emit(self.item_id, result.model_dump_json())


class ViewerDownloadJob(QThread):
    report = Signal(str, object)
    progress = Signal(int)
    archived = Signal(int, str)

    def __init__(self, parent, room, first, last, *, resume):
        super().__init__(parent)
        self.repo = parent.repo
        self.originals = parent.originals
        self.data = parent.data
        self.scope = room, first, last
        self.resume = resume

    def run(self):
        import pythoncom

        ids = set()

        def archive(path, sent, signature):
            item = self.repo.import_attachment_record(
                path, self.originals, expected=signature, return_existing=True,
                created_at=sent.replace(tzinfo=KST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            )
            if not item or not Path(item["original_path"]).is_file():
                raise OSError("보관본을 확인하지 못했습니다.")
            self.repo.link_photo_context(
                item["id"], self.scope[0], sent.replace(tzinfo=KST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            )
            ids.add(item["id"])
            self.archived.emit(item["id"], sent.date().isoformat())
            self.progress.emit(len(ids))

        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
            try:
                message = download_viewer_range(
                    *self.scope, self.data, self.isInterruptionRequested, archive, resume=self.resume,
                )
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:
            message = f"다운로드 또는 보관 중 중단했습니다 ({type(exc).__name__})."
        self.report.emit(message, ids)


class ChatCaptureJob(QThread):
    succeeded = Signal(int, int)
    failed = Signal(str)

    def __init__(self, parent, scope):
        super().__init__(parent)
        self.repo, self.data = parent.repo, parent.data
        self.scope = scope

    def run(self):
        import pythoncom

        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_MULTITHREADED)
            try:
                saved, skipped = download_chat_export(self.repo, self.data, *self.scope)
            finally:
                pythoncom.CoUninitialize()
        except ValueError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"채팅 내보내기 또는 보관 중 중단했습니다 ({type(exc).__name__}).")
        else:
            self.succeeded.emit(saved, skipped)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WORK ARCHIVE | 카카오톡 업무자료")
        self.resize(1240, 780)
        self.data = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        self.settings = QSettings("WorkArchive", "Appearance")
        self.archive_root = self.data
        workspace = self.settings.value("restored_archive", "", type=str)
        if len(workspace) == 32 and all(char in "0123456789abcdef" for char in workspace):
            candidate = self.data / "restored" / workspace
            if (candidate / "archive.db").is_file():
                self.archive_root = candidate
        self.repo = ArchiveRepository(self.archive_root / "archive.db")
        self.queue_settings = self.archive_queue_settings(self.archive_root)
        self.analysis_job = None
        self.chat_batch = None
        self.photo_inbox = None
        self.inbox_timer = QTimer(self)
        self.inbox_timer.setInterval(3500)
        self.inbox_timer.timeout.connect(self.poll_photo_inbox)
        self.drawer_timer = QTimer(self)
        self.drawer_timer.setSingleShot(True)
        self.drawer_timer.timeout.connect(self.run_drawer_selection)
        self.viewer_job = None
        self.viewer_timer = QTimer(self)
        self.viewer_timer.setSingleShot(True)
        self.viewer_timer.timeout.connect(self.start_viewer_download)
        self.chat_capture_job = None
        self.chat_capture_timer = QTimer(self)
        self.chat_capture_timer.setSingleShot(True)
        self.chat_capture_timer.timeout.connect(self.start_chat_capture)
        self.chat_repeat_timer = QTimer(self)
        self.chat_repeat_timer.timeout.connect(self.repeat_chat_capture)
        self.restore_chat_repeat()
        self.photos_only = False
        self.archive_view = "all"
        self.photo_page = 0
        root = QWidget()
        root.setObjectName("archiveRoot")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        self.sidebar = sidebar
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        brand = QLabel("WORK ARCHIVE")
        brand.setObjectName("brand")
        sidebar_layout.addWidget(brand)
        scroller = QScrollArea()
        scroller.setObjectName("navScroll")
        scroller.setWidgetResizable(True)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        navigation = QWidget()
        navigation.setObjectName("navContent")
        scroller.setWidget(navigation)
        sidebar_layout.addWidget(scroller, 1)
        nav = QVBoxLayout(navigation)
        nav.setContentsMargins(8, 0, 8, 8)
        nav.setSpacing(3)
        views = QButtonGroup(self)
        self.view_buttons = {}
        for label, photos in (("전체 자료", False), ("사진 자료", True)):
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setChecked(not photos)
            views.addButton(button)
            self.view_buttons[photos] = button
            button.clicked.connect(lambda checked, mode=photos: self.set_photo_view(mode))
            nav.addWidget(button)
        for label, mode in (("대화 자료", "chat"), ("분석 결과", "analysis")):
            button = QPushButton(label)
            button.setObjectName("nav")
            button.setCheckable(True)
            views.addButton(button)
            self.view_buttons[mode] = button
            button.clicked.connect(lambda checked, name=mode: self.set_archive_view(name))
            nav.addWidget(button)
        for group, actions in (
            ("수집", (("채팅방 대화 수집 (실험)", self.prepare_chat_capture),
                      ("대화 TXT 가져오기", self.import_chat),
                      ("날짜별 사진 다운로드 (실험)", self.prepare_viewer_download),
                      ("사진 수집 현황", self.show_photo_coverage),
                      ("서랍 선택·저장 (실험)", self.prepare_drawer_selection),
                      ("지정 폴더 확인", self.scan_inbox))),
            ("분석", (("날짜별 대화 분석", self.toggle_chat_batch),
                      ("사진 보관·분석", self.toggle_photo_batch),
                      ("사진 보관 이어받기", self.resume_photo_archive),
                      ("사진 분석 이어받기", self.resume_photo_batch),
                      ("사진 폴더 자동 처리", self.toggle_photo_inbox))),
            ("태그 정리", (("기존 분석에서 태그 채우기", self.fill_photo_tags),)),
            ("백업 및 복원", (("백업 만들기", self.export_archive_backup),
                            ("백업 복원", self.restore_archive_backup),
                            ("복원한 보관함 열기", self.open_restored_archive),
                            ("기본 보관함 열기", self.open_default_archive))),
            ("설정", (("가져올 폴더 설정", self.choose_inbox),
                    ("사진·첨부 저장 위치", self.choose_storage),
                    ("AI API 키 설정", self.configure_api_key),
                    ("화면 설정", self.appearance),
                    ("카카오톡 연결 진단", self.run_probe))),
        ):
            caption = QToolButton()
            caption.setText(group)
            caption.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            caption.setArrowType(Qt.ArrowType.RightArrow)
            caption.setCheckable(True)
            caption.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            caption.setObjectName("navGroup")
            nav.addWidget(caption)
            children = QWidget()
            children.setVisible(False)
            actions_layout = QVBoxLayout(children)
            actions_layout.setContentsMargins(12, 0, 0, 3)
            actions_layout.setSpacing(2)
            caption.toggled.connect(children.setVisible)
            caption.toggled.connect(lambda opened, control=caption: control.setArrowType(
                Qt.ArrowType.DownArrow if opened else Qt.ArrowType.RightArrow
            ))
            nav.addWidget(children)
            for label, action in actions:
                button = QPushButton(label)
                if action == self.toggle_photo_inbox:
                    self.photo_watch_button = button
                if action == self.toggle_chat_batch:
                    self.chat_batch_button = button
                if action == self.toggle_photo_batch:
                    self.photo_batch_button = button
                button.setObjectName("nav")
                button.clicked.connect(action)
                actions_layout.addWidget(button)
            caption.setChecked(group == "수집")
        nav.addStretch()
        layout.addWidget(sidebar)
        body = QWidget()
        body.setObjectName("archiveWorkspace")
        content = QVBoxLayout(body)
        content.setContentsMargins(22, 18, 22, 18)
        content.setSpacing(12)
        top = QHBoxLayout()
        self.heading = QLabel("업무자료")
        self.heading.setObjectName("heading")
        top.addWidget(self.heading)
        self.archive_label = QLabel("기본 보관함" if self.archive_root == self.data else "복원 보관함")
        self.archive_label.setObjectName("detailMeta")
        top.addWidget(self.archive_label)
        top.addStretch()
        for label, style, action in (("받은 파일 가져오기", "secondary", self.import_files),
                                     ("자료 추가", "primary", self.add_item)):
            button = QPushButton(label)
            button.setObjectName(style)
            button.clicked.connect(action)
            top.addWidget(button)
        content.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(8)
        listing = QFrame()
        listing.setObjectName("workspacePanel")
        listing_layout = QVBoxLayout(listing)
        listing_layout.setContentsMargins(12, 12, 12, 12)
        toolbar = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("제목·본문·분석·태그 검색")
        self.query.setClearButtonEnabled(True)
        self.query.setAccessibleName("자료 검색")
        toolbar.addWidget(self.query, 1)
        self.filter = QComboBox()
        self.filter.setAccessibleName("판정 필터")
        self.filter.addItem("모든 판정", "")
        for verdict, label in STATUS.items():
            self.filter.addItem(label, verdict.value)
        toolbar.addWidget(self.filter)
        listing_layout.addLayout(toolbar)
        list_info = QHBoxLayout()
        self.result_count = QLabel()
        self.result_count.setObjectName("sectionCount")
        list_info.addWidget(self.result_count, 1)
        self.date_filter = QLineEdit()
        self.date_filter.setObjectName("dateFilter")
        self.date_filter.setPlaceholderText("날짜  YYYY-MM-DD")
        self.date_filter.setAccessibleName("한국 날짜 필터")
        self.date_filter.setClearButtonEnabled(True)
        self.date_filter.setFixedWidth(137)
        list_info.addWidget(self.date_filter)
        self.tag_filter = QComboBox()
        self.tag_filter.setAccessibleName("사진 태그 필터")
        self.tag_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.tag_filter.setMinimumContentsLength(8)
        self.tag_filter.hide()
        list_info.addWidget(self.tag_filter)
        self.gallery_toggle = QPushButton("썸네일")
        self.gallery_toggle.setObjectName("secondary")
        self.gallery_toggle.setCheckable(True)
        self.gallery_toggle.setChecked(True)
        self.gallery_toggle.toggled.connect(self.refresh)
        self.gallery_toggle.hide()
        list_info.addWidget(self.gallery_toggle)
        listing_layout.addLayout(list_info)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.reset_page)
        self.query.textChanged.connect(lambda: self.search_timer.start())
        self.date_filter.textChanged.connect(lambda: self.search_timer.start())
        self.filter.currentIndexChanged.connect(self.reset_page)
        self.tag_filter.currentIndexChanged.connect(self.reset_page)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.query.setFocus)
        self.status = QLabel("자동 수집 꺼짐")
        self.status.setObjectName("archiveStatus")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["제목", "판정", "날짜 (한국)"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentCellChanged.connect(self.update_preview)
        self.records = QStackedWidget()
        self.records.addWidget(self.table)
        self.gallery = QListWidget()
        self.gallery.setObjectName("photoGallery")
        self.gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self.gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.gallery.setMovement(QListWidget.Movement.Static)
        self.gallery.setIconSize(QSize(112, 84))
        self.gallery.setGridSize(QSize(132, 116))
        self.gallery.setWordWrap(False)
        self.gallery.currentRowChanged.connect(self.update_preview)
        self.records.addWidget(self.gallery)
        self.empty_state = QFrame()
        self.empty_state.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.addStretch()
        self.empty_title = QLabel("등록된 자료가 없습니다")
        self.empty_title.setObjectName("emptyTitle")
        empty_layout.addWidget(self.empty_title, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.empty_action = QPushButton()
        self.empty_action.setObjectName("secondary")
        self.empty_action.clicked.connect(self.handle_empty_action)
        empty_layout.addWidget(self.empty_action, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.records.addWidget(self.empty_state)
        listing_layout.addWidget(self.records, 1)
        self.paging = QWidget()
        page_layout = QHBoxLayout(self.paging)
        page_layout.setContentsMargins(0, 0, 0, 0)
        self.previous_page = QPushButton("이전")
        self.next_page = QPushButton("다음")
        self.page_label = QLabel()
        self.page_label.setObjectName("sectionCount")
        page_layout.addStretch()
        for button, delta in ((self.previous_page, -1), (self.next_page, 1)):
            button.setObjectName("secondary")
            button.clicked.connect(lambda checked, step=delta: self.turn_page(step))
        page_layout.addWidget(self.previous_page)
        page_layout.addWidget(self.page_label)
        page_layout.addWidget(self.next_page)
        page_layout.addStretch()
        self.paging.hide()
        listing_layout.addWidget(self.paging)
        split.addWidget(listing)
        detail = QFrame()
        detail.setObjectName("workspacePanel")
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(14, 12, 14, 12)
        header = QLabel("자료 상세")
        header.setObjectName("sectionCount")
        detail_layout.addWidget(header)
        self.detail_title = QLabel()
        self.detail_title.setObjectName("panelHeading")
        self.detail_title.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_title.setWordWrap(True)
        detail_layout.addWidget(self.detail_title)
        self.detail_meta = QLabel()
        self.detail_meta.setObjectName("detailMeta")
        self.detail_meta.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_meta.setWordWrap(True)
        detail_layout.addWidget(self.detail_meta)
        self.photo_preview = QLabel()
        self.photo_preview.setObjectName("photoPreview")
        self.photo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.photo_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.photo_preview.setFixedHeight(210)
        self.photo_preview.hide()
        detail_layout.addWidget(self.photo_preview)
        self.detail_body = QPlainTextEdit()
        self.detail_body.setObjectName("previewBody")
        self.detail_body.setReadOnly(True)
        detail_layout.addWidget(self.detail_body, 1)
        self.detail_attachment = QLabel()
        self.detail_attachment.setObjectName("detailMeta")
        self.detail_attachment.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_attachment.setWordWrap(True)
        self.detail_attachment.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_layout.addWidget(self.detail_attachment)
        tags = QHBoxLayout()
        self.detail_tags = QLabel()
        self.detail_tags.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_tags.setObjectName("detailMeta")
        self.detail_tags.setWordWrap(True)
        tags.addWidget(self.detail_tags, 1)
        self.edit_tags_button = QPushButton("태그 편집")
        self.edit_tags_button.setObjectName("secondary")
        self.edit_tags_button.clicked.connect(self.edit_tags)
        tags.addWidget(self.edit_tags_button)
        self.photo_analysis_button = QPushButton("사진 분석")
        self.photo_analysis_button.setObjectName("secondary")
        self.photo_analysis_button.clicked.connect(self.analyze_selected_photo)
        tags.addWidget(self.photo_analysis_button)
        detail_layout.addLayout(tags)
        self.photo_context_button = QPushButton("대화 연결")
        self.photo_context_button.setObjectName("secondary")
        self.photo_context_button.clicked.connect(self.link_selected_photo)
        detail_layout.addWidget(self.photo_context_button)
        actions = QHBoxLayout()
        self.result_button = QPushButton("분석 결과")
        self.result_button.setObjectName("secondary")
        self.result_button.clicked.connect(self.show_selected_analysis)
        actions.addWidget(self.result_button)
        self.analyze_button = QPushButton("AI 분석")
        self.analyze_button.setObjectName("primary")
        self.analyze_button.clicked.connect(self.analyze_selected)
        actions.addWidget(self.analyze_button)
        detail_layout.addLayout(actions)
        split.addWidget(detail)
        split.setSizes([570, 370])
        content.addWidget(split, 1)
        content.addWidget(self.status)
        layout.addWidget(body, 1); self.setCentralWidget(root)
        self.apply_theme(self.settings.value("theme", "QUIET DESK"), self.settings.value("scale", 100, type=int))
        self.refresh()

    def apply_theme(self, theme, scale):
        self.theme = theme if theme in THEMES else "QUIET DESK"
        self.scale = min(140, max(90, scale))
        canvas, sidebar, accent, border = THEMES[self.theme]
        style = STYLE.replace("#F4F8FA", canvas).replace("#152D3D", sidebar)
        style = style.replace("#1E8084", accent).replace("#DFE7ED", border)
        nav_text = "#202120" if self.theme == "COLOR BLOCK" else "white"
        style += f"""
        QWidget {{ font-size:{14 * self.scale / 100:.1f}px; }}
        QLabel#brand {{ color:{nav_text}; font-size:{17 * self.scale / 100:.1f}px; }}
        QLabel#heading {{ font-size:{24 * self.scale / 100:.1f}px; }}
        QLabel#panelHeading {{ font-size:{20 * self.scale / 100:.1f}px; }}
        QToolButton#navGroup {{ color:{"#293238" if self.theme == "COLOR BLOCK" else "#AAB9D2"}; }}
        QPushButton#nav {{ color:{nav_text}; padding:{8 * self.scale / 100:.1f}px 9px; }}
        QPushButton#nav:hover {{ color:white; }}
        """
        QApplication.instance().setStyleSheet(style)
        self.sidebar.setFixedWidth(round(248 * max(1, self.scale / 100)))
        self.table.verticalHeader().setDefaultSectionSize(round(34 * self.scale / 100))

    def appearance(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("화면 설정")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("테마 미리보기"))
        previews = QGridLayout()
        group = QButtonGroup(dialog)
        theme_buttons = {}
        for index, (name, colors) in enumerate(THEMES.items()):
            card = QFrame()
            card.setObjectName("themePreview")
            card.setStyleSheet("QFrame#themePreview { background:white; border:1px solid #CBD5E1; border-radius:8px; }")
            card_layout = QVBoxLayout(card)
            choice = QRadioButton(name)
            choice.setChecked(name == self.theme)
            group.addButton(choice)
            theme_buttons[choice] = name
            card_layout.addWidget(choice)
            swatches = QHBoxLayout()
            for color in colors:
                chip = QFrame()
                chip.setFixedHeight(28)
                chip.setStyleSheet(f"background:{color}; border:1px solid #AAB5BE; border-radius:4px;")
                swatches.addWidget(chip)
            card_layout.addLayout(swatches)
            previews.addWidget(card, index // 2, index % 2)
        layout.addLayout(previews)
        form = QFormLayout()
        scale = QSpinBox()
        scale.setRange(90, 140)
        scale.setSingleStep(5)
        scale.setSuffix("%")
        scale.setValue(self.scale)
        reset = QPushButton("기본값으로 초기화")

        def preview(button=None):
            selected = theme_buttons.get(button, self.theme)
            self.apply_theme(selected, scale.value())
            self.settings.setValue("theme", self.theme)
            self.settings.setValue("scale", self.scale)

        group.buttonClicked.connect(preview)
        scale.valueChanged.connect(lambda: preview(group.checkedButton()))

        def reset_defaults():
            for button, name in theme_buttons.items():
                if name == "QUIET DESK":
                    button.setChecked(True)
                    break
            scale.setValue(100)
            preview(group.checkedButton())

        reset.clicked.connect(reset_defaults)
        form.addRow("글자 크기", scale)
        form.addRow(reset)
        layout.addLayout(form)
        dialog.exec()

    def refresh(self):
        current = self.selected_item()
        current_id = current["id"] if current else None
        query = self.query.text().strip()
        verdict = self.filter.currentData()
        tag = self.tag_filter.currentData() or ""
        day = self.date_filter.text().strip()
        limit = PHOTO_PAGE_SIZE if self.photos_only else 200
        rows = self.repo.search(query, verdict, limit + 1, photos=self.photos_only,
                                tag=tag if self.photos_only else "", offset=self.photo_page * limit,
                                mode=self.archive_view, day=day)
        if not rows and self.photo_page:
            self.photo_page = 0
            self.refresh()
            return
        self.rows = rows[:limit]
        suffix = " · 최근 200건 표시" if not self.photos_only and len(rows) > limit else ""
        noun = "사진" if self.photos_only else "자료"
        self.result_count.setText(f"{noun} {len(self.rows)}건{suffix}")
        self.previous_page.setEnabled(self.photo_page > 0)
        self.next_page.setEnabled(len(rows) > limit)
        self.page_label.setText(f"{self.photo_page + 1} 페이지")
        filtered = bool(query or day or verdict or (tag and self.photos_only))
        self.empty_title.setText(("조건에 맞는 사진이 없습니다" if self.photos_only else
                                  "조건에 맞는 자료가 없습니다") if filtered else
                                 ("등록된 사진이 없습니다" if self.photos_only else "등록된 자료가 없습니다"))
        self.empty_action.setText("검색 조건 초기화" if filtered else
                                  ("받은 사진 가져오기" if self.photos_only else "첫 자료 추가"))
        thumbnail_view = self.photos_only and self.gallery_toggle.isChecked()
        self.records.setCurrentWidget((self.gallery if thumbnail_view else self.table) if self.rows else self.empty_state)
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(self.rows))
        selection = 0
        for index, row in enumerate(self.rows):
            if row["id"] == current_id:
                selection = index
            values = (row["title"], STATUS[EvidenceStatus(row["evidence_status"])],
                      self.local_archive_time(row["photo_sent_utc"] or row["created_at"])[:10])
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                cell.setToolTip(f"<span>{escape(value)}</span>")
                self.table.setItem(index, column, cell)
        if self.rows:
            self.table.setCurrentCell(selection, 0)
        self.table.blockSignals(False)
        self.gallery.blockSignals(True)
        self.gallery.clear()
        if thumbnail_view:
            for row in self.rows:
                reader = QImageReader(str(self.data / row["original_path"]))
                reader.setAutoTransform(True)
                size = reader.size()
                if size.isValid():
                    reader.setScaledSize(size.scaled(self.gallery.iconSize(), Qt.AspectRatioMode.KeepAspectRatio))
                preview = reader.read() if size.isValid() else None
                card = QListWidgetItem(self.local_archive_time(row["photo_sent_utc"] or row["created_at"])[:10])
                if preview is not None and not preview.isNull():
                    card.setIcon(QIcon(QPixmap.fromImage(preview)))
                card.setToolTip(f"<span>{escape(row['title'])}</span>")
                self.gallery.addItem(card)
            if self.rows:
                self.gallery.setCurrentRow(selection)
        self.gallery.blockSignals(False)
        self.update_preview()

    def handle_empty_action(self):
        if (self.query.text().strip() or self.date_filter.text().strip() or self.filter.currentData()
                or (self.photos_only and self.tag_filter.currentData())):
            self.query.clear()
            self.date_filter.clear()
            self.filter.setCurrentIndex(0)
            self.tag_filter.setCurrentIndex(0)
            self.reset_page()
        elif self.photos_only:
            self.import_files()
        else:
            self.add_item()

    def set_photo_view(self, enabled):
        self.set_archive_view("photo" if enabled else "all")

    def set_archive_view(self, mode):
        self.archive_view = mode
        enabled = mode == "photo"
        self.photos_only = enabled
        self.view_buttons[{"photo": True, "all": False}.get(mode, mode)].setChecked(True)
        self.heading.setText({"photo": "사진 자료", "chat": "대화 자료", "analysis": "분석 결과"}.get(mode, "업무자료"))
        self.tag_filter.setVisible(enabled)
        self.gallery_toggle.setVisible(enabled)
        self.paging.setVisible(enabled)
        if enabled:
            self.reload_tags()
        self.reset_page()

    def reset_page(self):
        self.search_timer.stop()
        self.photo_page = 0
        self.refresh()

    def turn_page(self, delta):
        self.photo_page += delta
        self.refresh()

    def reload_tags(self):
        selected_tag = self.tag_filter.currentData()
        self.tag_filter.blockSignals(True)
        self.tag_filter.clear()
        self.tag_filter.addItem("모든 태그", "")
        for tag in self.repo.tags():
            self.tag_filter.addItem(tag, tag)
        self.tag_filter.setCurrentIndex(max(0, self.tag_filter.findData(selected_tag)))
        self.tag_filter.blockSignals(False)

    def selected_item(self):
        index = (self.gallery.currentRow() if self.records.currentWidget() is self.gallery
                 else self.table.currentRow())
        rows = getattr(self, "rows", ())
        return rows[index] if 0 <= index < len(rows) else None

    @staticmethod
    def local_archive_time(value):
        try:
            return datetime.fromisoformat(value).replace(tzinfo=timezone.utc).astimezone(KST).strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            return value

    def update_preview(self):
        row = self.selected_item()
        self.detail_title.setText(row["title"] if row else "선택한 자료가 없습니다")
        self.detail_meta.setText(
            f'{STATUS[EvidenceStatus(row["evidence_status"])]}  ·  '
            f'{self.local_archive_time(row["photo_sent_utc"] or row["created_at"])}' if row else ""
        )
        body = (row["content"] or "작성된 본문이 없습니다.") if row else ""
        attachment = str(self.data / row["original_path"]) if row and row["original_path"] else ""
        self.detail_attachment.setText(f"첨부: {Path(attachment).name}" if attachment else "")
        self.detail_attachment.setToolTip(f"<span>{escape(attachment)}</span>" if attachment else "")
        self.detail_attachment.setVisible(bool(attachment))
        is_photo = bool(attachment and Path(attachment).suffix.lower() in PHOTO_SUFFIXES)
        self.photo_preview.setVisible(is_photo)
        if is_photo:
            reader = QImageReader(attachment)
            reader.setAutoTransform(True)
            original_size = reader.size()
            if original_size.isValid():
                reader.setScaledSize(original_size.scaled(QSize(max(100, self.photo_preview.width() - 14), 190),
                                                           Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read() if original_size.isValid() else None
            if image is None or image.isNull():
                self.photo_preview.setText("이 사진을 미리 볼 수 없습니다.")
            else:
                self.photo_preview.setPixmap(QPixmap.fromImage(image))
        else:
            self.photo_preview.clear()
        self.edit_tags_button.setVisible(is_photo)
        self.photo_analysis_button.setVisible(is_photo)
        self.photo_analysis_button.setEnabled(
            bool(is_photo and Path(attachment).suffix.lower() in PHOTO_TYPES) and self.analysis_job is None
        )
        self.detail_tags.setVisible(is_photo)
        self.photo_context_button.setVisible(is_photo)
        if is_photo:
            tags = self.repo.tags(row["id"])
            self.detail_tags.setText(" · ".join(tags) if tags else "태그 없음")
            saved = self.repo.get_analysis(row["id"])
            if saved:
                try:
                    result = PhotoAnalysisResult.model_validate_json(saved)
                    body = result.summary
                    if result.relationship:
                        quotes = "\n".join(f"“{quote}”" for quote in result.conversation_evidence)
                        body = f"대화와의 관계\n{result.relationship}\n{quotes}\n\n사진 설명\n{body}"
                except ValueError:
                    pass
            link = self.repo.photo_context_link(row["id"])
            context = self.photo_context_text(row["id"]) if link else ""
            self.photo_analysis_button.setText("대화 기반 분석" if context else "사진 분석")
            if link:
                body += f"\n\n{link[0]} · 전후 대화 후보\n{context or '이 시각의 전후 대화가 보관되어 있지 않습니다.'}"
            elif not saved:
                body = "대화 연결로 채팅방을 지정한 뒤 사진을 분석할 수 있습니다."
        self.detail_body.setPlainText(body)
        self.analyze_button.setEnabled(bool(row and row["content"].strip()) and self.analysis_job is None)
        self.result_button.setEnabled(bool(row and self.repo.get_analysis(row["id"])))

    def analyze_selected(self):
        row = self.selected_item()
        if row:
            self.start_analysis(row)

    def edit_tags(self):
        row = self.selected_item()
        if row is None:
            return
        current = ", ".join(self.repo.tags(row["id"]))
        value, accepted = QInputDialog.getText(self, "사진 태그", "태그를 쉼표로 구분해 입력하세요.", text=current)
        if not accepted:
            return
        tags = list(dict.fromkeys(tag.strip() for tag in value.split(",") if tag.strip()))
        if len(tags) > 20 or any(len(tag) > 30 for tag in tags):
            QMessageBox.warning(self, "사진 태그", "태그는 최대 20개, 태그당 30자까지 입력할 수 있습니다.")
            return
        try:
            self.repo.set_tags(row["id"], tags)
        except sqlite3.Error:
            QMessageBox.warning(self, "사진 태그", "태그를 저장하지 못했습니다.")
            return
        self.reload_tags()
        self.refresh()

    def show_selected_analysis(self):
        row = self.selected_item()
        if row and (saved := self.repo.get_analysis(row["id"])):
            self.show_analysis(saved)

    def configure_api_key(self):
        dialog = QDialog(self)
        dialog.setObjectName("apiSettings")
        dialog.setWindowTitle("AI API 키 설정")
        dialog.setMinimumWidth(480)
        form = QFormLayout(dialog)
        provider_choice = QComboBox()
        provider_choice.addItems(PROVIDERS)
        provider_choice.setCurrentText(self.settings.value("analysis_provider", ACCOUNT, type=str))
        form.addRow("서비스", provider_choice)
        key_status = QLabel()
        form.addRow("등록 상태", key_status)
        entry = QLineEdit()
        entry.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("새 API 키", entry)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setText("저장")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        remove = buttons.addButton("저장된 키 삭제", QDialogButtonBox.ButtonRole.ActionRole)
        remove.clicked.connect(lambda: dialog.done(2))
        vault_available = False

        def update_status():
            nonlocal vault_available
            entry.clear()
            try:
                has_key = bool(credentials().get_password(SERVICE, provider_choice.currentText()))
                vault_available = True
            except Exception:
                has_key = False
                vault_available = False
            status = "등록됨" if has_key else "미등록"
            key_status.setText(status if vault_available else "Windows 자격 증명 관리자에 접근할 수 없습니다.")
            entry.setEnabled(vault_available)
            remove.setEnabled(has_key)
            save.setEnabled(False)

        provider_choice.currentTextChanged.connect(update_status)
        entry.textChanged.connect(lambda value: save.setEnabled(vault_available and bool(value.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        update_status()
        action = dialog.exec()
        provider = provider_choice.currentText()
        try:
            if action == QDialog.DialogCode.Accepted:
                credentials().set_password(SERVICE, provider, entry.text().strip())
                self.status.setText(f"{provider} API 키를 Windows 자격 증명 관리자에 저장했습니다.")
            elif action == 2:
                credentials().delete_password(SERVICE, provider)
                self.status.setText(f"저장된 {provider} API 키를 삭제했습니다.")
        except Exception:
            QMessageBox.warning(self, "API 키 설정", "API 키 설정을 변경할 수 없습니다.")
        finally:
            entry.clear()

    def start_analysis(self, row):
        if self.analysis_job is not None or not row["content"].strip():
            return
        previous = self.settings.value("analysis_provider", ACCOUNT, type=str)
        index = PROVIDERS.index(previous) if previous in PROVIDERS else 0
        provider, accepted = QInputDialog.getItem(self, "AI 분석 서비스", "서비스", PROVIDERS, index, False)
        if not accepted:
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle(f"{provider} 전송 확인")
        confirmation.setTextFormat(Qt.TextFormat.PlainText)
        confirmation.setText(
            f'“{row["title"]}”의 제목과 본문({len(row["content"]):,}자)을 {provider}에 전송합니다.\n'
            "첨부파일은 제외됩니다. API 사용료가 발생할 수 있습니다."
        )
        confirmation.setDetailedText(f'{row["title"]}\n\n{row["content"]}')
        confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirmation.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            has_key = bool(credentials().get_password(SERVICE, provider))
        except Exception:
            has_key = False
        if not has_key:
            QMessageBox.warning(self, "AI 분석", f"AI API 키 설정에서 {provider} 키를 등록하세요.")
            return
        if self.analysis_job is not None:
            return
        self.settings.setValue("analysis_provider", provider)
        self.run_analysis_job(AnalysisJob(row, self, provider))

    def run_analysis_job(self, job):
        self.analysis_job = job
        self.update_preview()
        job.succeeded.connect(self.save_analysis)
        job.failed.connect(self.analysis_failed)
        job.finished.connect(self.analysis_finished)
        self.status.setText(f"{job.provider} 분석 중…")
        job.start()

    def analysis_failed(self, message):
        self.stop_chat_batch()
        self.status.setText(f"분석 실패 · {message}")
        if not self.analysis_job.automatic:
            QMessageBox.warning(self, "AI 분석", message)

    def analysis_finished(self):
        self.analysis_job.deleteLater()
        self.analysis_job = None
        self.update_preview()
        if self.chat_batch is not None:
            self.next_chat_batch_item()

    def save_analysis(self, item_id, result):
        try:
            if getattr(self.analysis_job, "photo", None):
                tags = PhotoAnalysisResult.model_validate_json(result).archive_tags()
                self.repo.save_analysis(item_id, result, tags=tags)
            else:
                self.repo.save_analysis(item_id, result)
        except sqlite3.Error:
            self.stop_chat_batch()
            self.status.setText("AI 분석 결과 저장 실패")
            if not self.analysis_job.automatic:
                QMessageBox.warning(self, "AI 분석", "결과를 로컬 DB에 저장하지 못했습니다.")
        else:
            if getattr(self.analysis_job, "photo", None):
                self.reload_tags()
            self.status.setText("AI 분석 결과를 저장했습니다.")
        if not self.analysis_job.automatic:
            self.show_analysis(result)

    def show_analysis(self, result):
        data = PhotoAnalysisResult.model_validate_json(result)
        dialog = QDialog(self)
        dialog.setWindowTitle("AI 분석 결과 · 검토 필요")
        dialog.resize(620, 440)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        evidence = "\n".join(data.evidence) or "없음"
        review = "\n".join(data.needs_review) or "없음"
        connection = ""
        if data.relationship:
            connection = f"대화와의 관계\n{data.relationship}\n\n"
        if data.conversation_evidence:
            quotes = "\n".join(f"“{quote}”" for quote in data.conversation_evidence)
            connection += f"관련 대화 근거\n{quotes}\n\n"
        text.setPlainText(
            f"분류: {data.category}\n모델 신뢰도: {data.confidence}/100\n\n"
            f"{connection}요약\n{data.summary}\n\n판단 근거\n{evidence}\n\n확인 필요\n{review}"
        )
        layout.addWidget(text)
        dialog.exec()

    def closeEvent(self, event):
        if self.chat_capture_job is not None:
            self.status.setText("채팅 원문 보관이 끝난 뒤 창을 닫을 수 있습니다.")
            event.ignore()
        elif self.viewer_job is not None:
            self.viewer_job.requestInterruption()
            self.status.setText("사진 다운로드를 중단하고 있습니다. 작업이 끝난 뒤 창을 닫을 수 있습니다.")
            event.ignore()
        elif self.analysis_job is not None:
            self.status.setText("AI 분석이 끝난 뒤 창을 닫을 수 있습니다.")
            event.ignore()
        else:
            super().closeEvent(event)

    def add_item(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("업무자료 직접 추가")
        form = QFormLayout(dialog)
        title, content, verdict = QLineEdit(), QPlainTextEdit(), QComboBox()
        for key, label in STATUS.items():
            verdict.addItem(label, key.value)
        verdict.setCurrentIndex(2)
        attachment = QPushButton("사진 또는 파일 선택")
        selected = None

        def choose():
            nonlocal selected
            filename, _ = QFileDialog.getOpenFileName(dialog, "첨부파일 선택")
            if filename:
                selected = Path(filename)
                attachment.setText(selected.name)

        def save():
            if not title.text().strip() or not (content.toPlainText().strip() or selected):
                QMessageBox.warning(dialog, "입력 확인", "제목과 내용 또는 첨부파일을 입력하세요.")
                return
            destination = None
            try:
                if selected:
                    folder = new_attachment_folder(self.originals)
                    destination = folder / selected.name
                    shutil.copyfile(selected, destination)
                self.repo.add(ArchiveItem("manual", title.text().strip(), content.toPlainText(),
                                          EvidenceStatus(verdict.currentData()), str(destination) if destination else None))
            except Exception as exc:
                if destination:
                    with suppress(OSError):
                        destination.unlink(missing_ok=True)
                        destination.parent.rmdir()
                QMessageBox.warning(dialog, "저장 실패", str(exc))
                return
            dialog.accept()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        attachment.clicked.connect(choose)
        for label, widget in (("제목", title), ("내용", content), ("판정", verdict), ("첨부", attachment)):
            form.addRow(label, widget)
        form.addRow(buttons)
        if dialog.exec():
            self.refresh()

    @property
    def originals(self):
        configured = self.settings.value(self.originals_setting, "", type=str)
        if configured:
            return Path(configured)
        if self.archive_root != self.data:
            return self.archive_root / "originals"
        if getattr(sys, "frozen", False):
            return Path(sys.executable).resolve().parent / "photo"
        return self.data / "photo"

    @property
    def originals_setting(self):
        return "originals" if self.archive_root == self.data else f"originals_{self.archive_root.name}"

    def choose_storage(self):
        dialog = QMessageBox(self)
        dialog.setWindowTitle("사진·첨부 저장 위치")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"현재 위치: {self.originals}\n이 설정은 앞으로 추가하는 파일에 적용됩니다.")
        select = dialog.addButton("폴더 지정…", QMessageBox.ButtonRole.ActionRole)
        reset = dialog.addButton("기본 위치 사용", QMessageBox.ButtonRole.ResetRole)
        dialog.addButton(QMessageBox.StandardButton.Close)
        dialog.exec()
        if dialog.clickedButton() == select:
            path = QFileDialog.getExistingDirectory(self, "사진·첨부 저장 폴더 선택", str(self.originals.parent))
            if not path:
                return
            self.settings.setValue(self.originals_setting, path)
        elif dialog.clickedButton() == reset:
            self.settings.remove(self.originals_setting)
        else:
            return
        self.status.setText(f"새 사진·첨부 저장 위치: {self.originals}")

    def import_files(self):
        filenames, _ = QFileDialog.getOpenFileNames(self, "카카오톡에서 내려받은 파일 선택")
        self.import_paths([Path(name) for name in filenames])

    def import_chat(self):
        filename, _ = QFileDialog.getOpenFileName(self, "카카오톡 내보내기 파일 선택",
                                                 self.settings.value("chat_export_path", "", type=str),
                                                 "텍스트 (*.txt)")
        if not filename:
            return
        path = Path(filename)
        try:
            days = [message[0].date() for message in read_chat_export(path)]
            if not days:
                raise ValueError
        except (OSError, ValueError):
            QMessageBox.warning(self, "대화 가져오기", "지원하는 PC 카카오톡 대화 내보내기 형식이 아닙니다.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("대화 가져오기 범위")
        form = QFormLayout(dialog)
        room = QLineEdit(self.settings.value("chat_import_room", "", type=str))
        first = QLineEdit(self.settings.value("chat_import_first", min(days).isoformat(), type=str))
        last = QLineEdit(max(days).isoformat())
        form.addRow(QLabel(f"파일 범위  {min(days)} ~ {max(days)} (한국 시간)"))
        form.addRow("채팅방 이름", room)
        form.addRow("시작일 (YYYY-MM-DD)", first)
        form.addRow("종료일 (YYYY-MM-DD)", last)
        form.addRow(QLabel("같은 방 이름을 사용하면 이미 저장된 메시지는 건너뜁니다."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        while dialog.exec():
            try:
                start, end = date.fromisoformat(first.text().strip()), date.fromisoformat(last.text().strip())
                name = room.text().strip()
                if not name or start > end:
                    raise ValueError
            except ValueError:
                QMessageBox.warning(self, "대화 가져오기", "채팅방 이름과 올바른 시작일·종료일을 입력하세요.")
                continue
            try:
                saved, skipped = import_chat_export(self.repo, path, name, start, end)
            except (OSError, ValueError, sqlite3.Error):
                QMessageBox.warning(self, "대화 가져오기", "내보내기 파일을 읽거나 저장하지 못했습니다.")
                return
            self.settings.setValue("chat_import_room", name)
            self.settings.setValue("chat_export_path", filename)
            self.settings.setValue("chat_import_first", start.isoformat())
            self.refresh()
            self.status.setText(f"대화 등록 {saved}건 · 이미 저장됨 {skipped}건")
            return

    def toggle_chat_batch(self):
        if self.chat_batch is not None:
            if self.batch_kind == "대화":
                self.cancel_batch()
            return
        if self.analysis_job is not None:
            QMessageBox.information(self, "날짜별 대화 분석", "진행 중인 분석이 끝난 뒤 다시 실행하세요.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("날짜별 대화 분석")
        form = QFormLayout(dialog)
        saved_room = self.settings.value("chat_import_room", "", type=str)
        saved_first = self.settings.value("chat_import_first", date.today().isoformat(), type=str)
        room = QLineEdit(self.settings.value("batch_room", saved_room, type=str))
        first = QLineEdit(self.settings.value("batch_first", saved_first, type=str))
        last = QLineEdit(self.settings.value("batch_last", date.today().isoformat(), type=str))
        provider_choice = QComboBox()
        provider_choice.addItems(PROVIDERS)
        provider_choice.setCurrentText(self.settings.value("batch_provider", "DeepSeek", type=str))
        form.addRow("채팅방 이름", room)
        form.addRow("시작일 (YYYY-MM-DD)", first)
        form.addRow("종료일 (YYYY-MM-DD)", last)
        form.addRow("분석 서비스", provider_choice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        name = room.text().strip()
        provider = provider_choice.currentText()
        try:
            start, end = date.fromisoformat(first.text().strip()), date.fromisoformat(last.text().strip())
            if not name or "] " in name or start > end:
                raise ValueError
            rows = pending_chat_analysis(self.repo, name, start, end)
        except (ValueError, OverflowError, sqlite3.Error):
            QMessageBox.warning(self, "날짜별 대화 분석", "채팅방 이름과 시작일·종료일을 확인하세요.")
            return
        if not rows:
            QMessageBox.information(self, "날짜별 대화 분석", "선택한 기간에 분석할 미완료 대화가 없습니다.")
            return
        try:
            has_key = bool(credentials().get_password(SERVICE, provider))
        except Exception:
            has_key = False
        if not has_key:
            QMessageBox.warning(self, "날짜별 대화 분석", f"AI API 키 설정에서 {provider} 키를 등록하세요.")
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("대화 본문 전송 확인")
        confirm.setTextFormat(Qt.TextFormat.PlainText)
        confirm.setText(
            f"채팅방 {name} · {start} ~ {end} (한국 시간)\n"
            f"미완료 대화 {len(rows)}건의 본문을 {provider}에 전송합니다. "
            "채팅방과 작성자 이름은 별도 필드로 전송하지 않습니다. AI 사용료가 발생할 수 있습니다."
        )
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirm.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirm.exec() != QMessageBox.StandardButton.Yes or self.analysis_job is not None:
            return
        for key, value in (("room", name), ("first", start.isoformat()), ("last", end.isoformat()), ("provider", provider)):
            self.settings.setValue(f"batch_{key}", value)
        self.begin_batch(rows, provider, "대화")

    def begin_batch(self, rows, provider, kind):
        self.chat_batch = deque(rows)
        self.chat_batch_provider = provider
        self.chat_batch_total = len(rows)
        self.batch_kind = kind
        button = self.photo_batch_button if kind == "사진" else self.chat_batch_button
        other = self.chat_batch_button if kind == "사진" else self.photo_batch_button
        button.setText(f"{kind} 분석 중지")
        other.setEnabled(False)
        self.next_chat_batch_item()

    def stop_chat_batch(self):
        self.chat_batch = None
        self.chat_batch_button.setText("날짜별 대화 분석")
        self.photo_batch_button.setText("날짜별 사진 보관·분석")
        self.chat_batch_button.setEnabled(True)
        self.photo_batch_button.setEnabled(True)

    def cancel_batch(self):
        self.stop_chat_batch()
        self.status.setText("일괄 분석을 중지했습니다. 진행 중인 마지막 요청은 완료될 수 있습니다.")

    def next_chat_batch_item(self):
        if not self.chat_batch:
            kind = self.batch_kind
            self.stop_chat_batch()
            self.status.setText(f"날짜별 {kind} 분석 완료 · 결과를 로컬에 저장했습니다.")
            return
        row = dict(self.chat_batch.popleft())
        photo = Path(row["original_path"]) if self.batch_kind == "사진" else None
        if not photo:
            row["title"] = "카카오톡 대화"
        self.run_analysis_job(AnalysisJob(row, self, self.chat_batch_provider, photo=photo, automatic=True,
                                          context=row.get("photo_context", "")))
        self.status.setText(f"{self.batch_kind} 분석 {self.chat_batch_total - len(self.chat_batch)} / {self.chat_batch_total}")

    def toggle_photo_batch(self):
        if self.chat_batch is not None:
            if self.batch_kind == "사진":
                self.cancel_batch()
            return
        if self.analysis_job is not None:
            QMessageBox.information(self, "날짜별 사진", "진행 중인 분석이 끝난 뒤 다시 실행하세요.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "카카오톡에서 저장한 사진 폴더", self.settings.value("photo_batch_folder", "", type=str)
        )
        if not folder:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("날짜별 사진 보관")
        form = QFormLayout(dialog)
        today = date.today().isoformat()
        first = QLineEdit(self.settings.value("photo_batch_first", today, type=str))
        last = QLineEdit(self.settings.value("photo_batch_last", today, type=str))
        room = QLineEdit(self.settings.value("photo_batch_room", "", type=str))
        form.addRow("시작일 (YYYY-MM-DD)", first)
        form.addRow("종료일 (YYYY-MM-DD)", last)
        form.addRow("같은 방의 사진이면 방 이름", room)
        reanalyze = QCheckBox("기존 분석 사진도 다시 분석")
        form.addRow(reanalyze)
        form.addRow(QLabel("카카오톡 기본 파일명에 기록된 한국 날짜를 사용합니다."))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        try:
            start, end = date.fromisoformat(first.text().strip()), date.fromisoformat(last.text().strip())
            if start > end:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "날짜별 사진", "폴더와 날짜 범위를 확인하세요.")
            return
        for key, value in (("folder", folder), ("first", start.isoformat()), ("last", end.isoformat()),
                           ("room", room.text().strip())):
            self.settings.setValue(f"photo_batch_{key}", value)
        self.settings.sync()
        self.archive_dated_photos(Path(folder), start, end, offer_analysis=True,
                                  reanalyze=reanalyze.isChecked())

    def resume_photo_archive(self):
        if self.analysis_job is not None or self.chat_batch is not None:
            QMessageBox.information(self, "사진 보관 이어받기", "진행 중인 분석이 끝난 뒤 다시 실행하세요.")
            return
        folder = self.settings.value("photo_batch_folder", "", type=str)
        try:
            start = date.fromisoformat(self.settings.value("photo_batch_first", "", type=str))
            end = date.fromisoformat(self.settings.value("photo_batch_last", "", type=str))
            if not folder or start > end:
                raise ValueError
        except ValueError:
            QMessageBox.information(self, "사진 보관 이어받기", "날짜별 사진 보관·분석에서 폴더와 기간을 먼저 지정하세요.")
            return
        self.archive_dated_photos(Path(folder), start, end, offer_analysis=False)

    def archive_dated_photos(self, folder, start, end, *, offer_analysis, reanalyze=False):
        try:
            photos = dated_kakao_photos(folder, start, end)
        except OSError:
            QMessageBox.warning(self, "날짜별 사진", "저장된 사진 폴더를 읽을 수 없습니다.")
            return
        if not photos:
            self.status.setText("지정 기간에 해당하는 카카오톡 기본 파일명 사진이 없습니다.")
            return
        pending = {}
        unavailable = 0
        room = self.settings.value("photo_batch_room", "", type=str)
        for path, sent, signature in photos:
            try:
                sent_utc = sent.replace(tzinfo=KST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                item = self.repo.import_attachment_record(
                    path, self.originals, expected=signature, return_existing=True,
                    created_at=sent_utc,
                )
                if not item or not Path(item["original_path"]).is_file():
                    unavailable += 1
                    continue
                if room:
                    self.repo.link_photo_context(item["id"], room, sent_utc)
                if reanalyze or not self.repo.get_analysis(item["id"]):
                    pending[item["id"]] = item
            except (OSError, sqlite3.Error):
                unavailable += 1
        self.refresh()
        self.status.setText(f"사진 확보 {len(photos) - unavailable}건 · 읽기 실패 {unavailable}건 · 분석 후보 {len(pending)}건")
        self.queue_settings.setValue("photo_batch_pending_ids", json.dumps(list(pending)))
        self.queue_settings.sync()
        if pending and offer_analysis:
            self.confirm_photo_batch(list(pending.values()), f"{start} ~ {end} 기간")

    def resume_photo_batch(self):
        if self.analysis_job is not None or self.chat_batch is not None:
            QMessageBox.information(self, "사진 분석 이어받기", "진행 중인 분석이 끝난 뒤 다시 실행하세요.")
            return
        try:
            ids = json.loads(self.queue_settings.value("photo_batch_pending_ids", "[]", type=str))
            if not isinstance(ids, list) or any(type(item_id) is not int for item_id in ids):
                raise ValueError
            rows = self.repo.pending_photo_records(dict.fromkeys(ids))
        except (ValueError, sqlite3.Error):
            QMessageBox.warning(self, "사진 분석 이어받기", "이전 작업 목록을 읽지 못했습니다.")
            return
        if not rows:
            QMessageBox.information(self, "사진 분석 이어받기", "이전 작업에 남은 사진이 없습니다.")
            return
        usable = [row for row in rows if Path(row["original_path"]).is_file()]
        if not usable:
            QMessageBox.warning(self, "사진 분석 이어받기", "보관된 사진 파일을 찾을 수 없습니다.")
            return
        missing = len(rows) - len(usable)
        label = f"마지막 작업 (로컬 파일 누락 {missing}건 제외)" if missing else "마지막 작업"
        self.confirm_photo_batch(usable, label)

    def confirm_photo_batch(self, pending, label):
        if not self.has_deepseek_key():
            QMessageBox.information(self, "날짜별 사진", "사진을 보관했습니다. 분석하려면 DeepSeek 키를 등록하세요.")
            return
        rows = [dict(item, photo_context=self.photo_context_text(item["id"])) for item in pending]
        linked = [item for item in rows if item["photo_context"]]
        dialog = QMessageBox(self)
        dialog.setWindowTitle("사진 전송 확인")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"{label}의 사진 {len(rows)}장을 DeepSeek로 전송합니다. "
                       f"전후 대화가 연결된 사진은 {len(linked)}장입니다. API 사용료가 발생할 수 있습니다.")
        combined = None
        if linked:
            dialog.setDetailedText("\n\n".join(f"{item['title']}\n{item['photo_context']}" for item in linked))
            combined = dialog.addButton("사진과 전후 대화 전송", QMessageBox.ButtonRole.AcceptRole)
        image_only = dialog.addButton("사진만 전송", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is not None and clicked in (combined, image_only) and self.analysis_job is None:
            self.begin_batch(rows if clicked == combined else pending, "DeepSeek", "사진")

    def show_photo_coverage(self):
        source, _ = QFileDialog.getOpenFileName(
            self, "비교할 채팅방 내보내기 TXT",
            self.settings.value("coverage_export", self.settings.value("chat_export_path", "", type=str), type=str),
            "텍스트 (*.txt)",
        )
        if not source:
            return
        folder = QFileDialog.getExistingDirectory(
            self, "같은 채팅방에서 저장한 사진만 있는 폴더",
            self.settings.value("coverage_folder", self.settings.value("photo_batch_folder", "", type=str), type=str),
        )
        if not folder:
            return
        try:
            minutes = photo_coverage_by_minute(Path(source), Path(folder), date.min, date.max)
        except (OSError, ValueError):
            QMessageBox.warning(self, "사진 수집 현황", "내보내기 TXT나 사진 폴더를 읽을 수 없습니다.")
            return
        self.settings.setValue("coverage_export", source)
        self.settings.setValue("coverage_folder", folder)
        dialog = QDialog(self)
        dialog.setWindowTitle("사진 수집 현황")
        dialog.resize(660, 520)
        layout = QVBoxLayout(dialog)
        notice = QLabel()
        layout.addWidget(notice)
        granularity = QComboBox()
        granularity.addItems(["날짜별", "분 단위"])
        layout.addWidget(granularity)
        hint = QLabel("채팅 TXT의 사진 표시와 같은 방의 기본 파일명을 날짜별로 비교합니다. "
                      "장수가 같아도 개별 사진 일치는 확인되지 않습니다.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table = QTableWidget(0, 5)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table, 1)
        daily = {}
        for minute, expected, found, messages in minutes:
            totals = daily.setdefault(minute.date(), [0, 0, 0])
            for index, value in enumerate((expected, found, messages)):
                totals[index] += value
        days = [(day, *totals) for day, totals in daily.items()]

        def update_scope():
            precise = granularity.currentIndex() == 1
            rows = minutes if precise else days
            table.setHorizontalHeaderLabels(["한국 시간", "대화에 표시", "폴더에서 확인", "차이", "연결 상태"])
            table.setRowCount(len(rows))
            first_gap = None
            for index, (moment, expected, found, messages) in enumerate(rows):
                label = moment.strftime("%Y-%m-%d %H:%M") if precise else moment.isoformat()
                diff = expected - found
                status = f"{diff}장 부족 가능" if diff > 0 else f"{-diff}장 더 있음" if diff < 0 else "장수 일치"
                match = "같은 분에 복수 메시지" if precise and messages > 1 else "개별 일치 미확인"
                for col, value in enumerate((label, str(expected), str(found), status, match)):
                    table.setItem(index, col, QTableWidgetItem(value))
                if first_gap is None and diff > 0:
                    first_gap = index, label
            notice.setText(f"가장 오래된 보완 후보: {first_gap[1]}" if first_gap else
                           ("장수 기준 부족한 구간이 없습니다." if rows else "비교할 사진 표시 또는 파일이 없습니다."))
            if first_gap:
                table.selectRow(first_gap[0])
                table.scrollToItem(table.item(first_gap[0], 0))

        granularity.currentIndexChanged.connect(update_scope)
        update_scope()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def has_deepseek_key(self):
        try:
            return bool(credentials().get_password(SERVICE, "DeepSeek"))
        except Exception:
            return False

    def analyze_selected_photo(self):
        row = self.selected_item()
        if not row or not row["original_path"] or self.analysis_job is not None:
            return
        photo = self.data / row["original_path"]
        if photo.suffix.lower() not in PHOTO_TYPES or not photo.is_file():
            QMessageBox.warning(self, "사진 분석", "지원되는 사진 파일을 찾을 수 없습니다.")
            return
        if not self.has_deepseek_key():
            QMessageBox.warning(self, "사진 분석", "AI API 키 설정에서 DeepSeek 키를 등록하세요.")
            return
        context = self.photo_context_text(row["id"])
        dialog = QMessageBox(self)
        dialog.setWindowTitle("사진 분석 전송 확인")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText("선택한 사진을 DeepSeek로 전송합니다. 대화와 함께 분석을 선택하면 아래 대화 후보도 전송합니다."
                       if context else "선택한 사진 한 장을 DeepSeek로 전송합니다.")
        if context:
            dialog.setDetailedText(context)
            combined = dialog.addButton("대화와 함께 분석", QMessageBox.ButtonRole.AcceptRole)
        else:
            combined = None
        image_only = dialog.addButton("사진만 분석", QMessageBox.ButtonRole.ActionRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is not None and clicked in (image_only, combined) and self.analysis_job is None:
            self.run_analysis_job(AnalysisJob(row, self, "DeepSeek", photo=photo,
                                              context=context if clicked == combined else ""))

    def photo_context_text(self, item_id):
        rows = [(sent, body.strip()) for sent, body in self.repo.photo_context_messages(item_id)
                if body.strip() and not MEDIA_MARKER.fullmatch(body.strip())][:8]
        return "\n".join(
            f"{datetime.fromisoformat(sent).replace(tzinfo=timezone.utc).astimezone(KST):%m-%d %H:%M}  {body[:320]}"
            for sent, body in sorted(rows)
        )

    def link_selected_photo(self):
        row = self.selected_item()
        if not row or not row["original_path"]:
            return
        match = KAKAO_PHOTO_NAME.fullmatch(Path(row["original_path"]).stem)
        if not match:
            self.status.setText("대화 연결에는 카카오톡 기본 파일명에 기록된 사진 시각이 필요합니다.")
            return
        try:
            sent = datetime.strptime("".join(match.groups()), "%Y%m%d%H%M%S")
        except ValueError:
            self.status.setText("사진 파일명에서 유효한 시각을 찾지 못했습니다.")
            return
        link = self.repo.photo_context_link(row["id"])
        previous = link[0] if link else self.settings.value("chat_import_room", "", type=str)
        room, accepted = QInputDialog.getText(self, "사진과 대화 연결", "이 사진을 받은 채팅방 이름", text=previous)
        if accepted and room.strip():
            self.repo.link_photo_context(
                row["id"], room.strip(), sent.replace(tzinfo=KST).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                replace=True,
            )
            self.refresh()

    def fill_photo_tags(self):
        entries = []
        for item_id, path, result in self.repo.attachment_analyses():
            if Path(path).suffix.lower() in PHOTO_SUFFIXES:
                try:
                    parsed = PhotoAnalysisResult.model_validate_json(result)
                except ValueError:
                    continue
                if parsed.category in CATEGORIES:
                    entries.extend((item_id, tag) for tag in parsed.archive_tags())
        added = self.repo.add_tags(entries)
        self.reload_tags()
        self.refresh()
        self.status.setText(f"기존 분석에서 사진 태그 {added}개를 추가했습니다.")

    def toggle_photo_inbox(self):
        if self.photo_inbox is not None:
            self.inbox_timer.stop()
            self.photo_inbox = None
            self.photo_watch_button.setText("사진 폴더 자동 처리")
            self.status.setText("사진 폴더 자동 처리를 중지했습니다. 이미 시작한 분석은 완료될 수 있습니다.")
            return
        if not self.has_deepseek_key():
            QMessageBox.warning(self, "사진 자동 처리", "AI API 키 설정에서 DeepSeek 키를 등록하세요.")
            return
        folder = QFileDialog.getExistingDirectory(
            self, "자동 처리할 업무 사진 전용 폴더", self.settings.value("photo_inbox", "", type=str)
        )
        if not folder:
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle("업무 사진 자동 전송 확인")
        confirmation.setTextFormat(Qt.TextFormat.PlainText)
        confirmation.setText(
            f"전송 대상 폴더: {folder}\n\n"
            "시작 후 이 폴더에 새로 들어온 JPG·PNG·WebP(최대 20MB)를 로컬에 저장한 뒤 "
            "DeepSeek로 전송합니다. 앱이 실행되는 동안 동작하며 API 사용료가 발생할 수 있습니다. "
            "전송을 허용한 업무 사진 전용 폴더만 지정하세요."
        )
        confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirmation.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            self.photo_inbox = PhotoInbox(Path(folder))
        except OSError:
            QMessageBox.warning(self, "사진 자동 처리", "지정한 폴더를 읽을 수 없습니다.")
            return
        self.settings.setValue("photo_inbox", folder)
        self.photo_watch_button.setText("사진 자동 처리 중지")
        self.status.setText(f"사진 자동 처리 켜짐 · {folder}")
        self.inbox_timer.start()

    def poll_photo_inbox(self):
        if self.photo_inbox is None or self.analysis_job is not None or QApplication.activeModalWidget():
            return
        try:
            photo = self.photo_inbox.next_photo()
            if photo is None:
                return
            path, signature = photo
            item = self.repo.import_attachment_record(path, self.originals, expected=signature)
        except (OSError, sqlite3.Error):
            self.status.setText("사진 자동 처리 중 폴더 읽기 또는 저장에 실패했습니다.")
            return
        if item is None:
            return
        self.refresh()
        self.run_analysis_job(AnalysisJob(item, self, "DeepSeek", photo=Path(item["original_path"]), automatic=True))

    def choose_inbox(self):
        current = self.settings.value("inbox", "", type=str)
        folder = QFileDialog.getExistingDirectory(self, "업무자료 전용 다운로드 폴더 선택", current)
        if folder:
            self.settings.setValue("inbox", folder)
            self.status.setText(f"가져올 폴더: {folder}")
        return folder

    def scan_inbox(self):
        folder = self.settings.value("inbox", "", type=str) or self.choose_inbox()
        if not folder:
            return
        try:
            files = sorted(path for path in Path(folder).iterdir()
                           if not path.is_symlink() and path.is_file()
                           and path.suffix.lower() not in {".tmp", ".part", ".crdownload"})
        except OSError as exc:
            self.status.setText(f"폴더를 읽을 수 없습니다: {exc}")
            return
        if not files:
            self.status.setText("가져올 파일이 없습니다.")
            return
        self.import_paths(files)

    def import_paths(self, filenames):
        if not filenames:
            return
        added = duplicates = 0
        failures = []
        for path in filenames:
            try:
                if self.repo.import_attachment(path, self.originals):
                    added += 1
                else:
                    duplicates += 1
            except (OSError, sqlite3.Error) as exc:
                failures.append(f"{path.name}: {exc}")
        self.refresh()
        self.status.setText(f"등록 {added}건 · 중복 {duplicates}건 · 실패 {len(failures)}건")
        if failures:
            QMessageBox.warning(self, "파일 가져오기 오류", "\n".join(failures))

    def archive_available(self):
        busy = (self.analysis_job is not None or self.chat_batch is not None
                or self.viewer_job is not None or self.chat_capture_job is not None
                or self.photo_inbox is not None or self.viewer_timer.isActive()
                or self.chat_capture_timer.isActive() or self.drawer_timer.isActive())
        if busy:
            self.status.setText("진행 중인 수집 또는 분석을 마친 뒤 보관함 작업을 실행하세요.")
        return not busy

    def export_archive_backup(self):
        if not self.archive_available():
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "보관함 백업 저장", f"KakaoWorkArchive-{date.today()}.zip", "보관함 백업 (*.zip)",
        )
        if not filename:
            return
        try:
            write_backup(self.repo, self.archive_root, Path(filename))
        except (OSError, ValueError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "백업 만들기", str(exc))
            return
        self.status.setText("대화·사진·태그·분석 결과를 백업했습니다.")

    def restore_archive_backup(self):
        if not self.archive_available():
            return
        filename, _ = QFileDialog.getOpenFileName(self, "보관함 백업 선택", "", "보관함 백업 (*.zip)")
        if not filename:
            return
        try:
            restored = restore_backup(Path(filename), self.data / "restored")
            self.switch_archive(restored)
        except (OSError, ValueError, sqlite3.Error, BadZipFile) as exc:
            QMessageBox.warning(self, "백업 복원", str(exc))
            return
        self.status.setText("백업을 별도 보관함으로 열었습니다.")

    def open_default_archive(self):
        if self.archive_available():
            self.switch_archive(self.data)
            self.status.setText("기본 보관함을 열었습니다.")

    def open_restored_archive(self):
        if not self.archive_available():
            return
        folders = sorted((self.data / "restored").glob("*/archive.db"),
                         key=lambda path: path.stat().st_mtime, reverse=True)
        if not folders:
            self.status.setText("복원한 보관함이 없습니다.")
            return
        choices = {
            f"{datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M} · {path.parent.name[:8]}": path.parent
            for path in folders
        }
        choice, accepted = QInputDialog.getItem(self, "복원 보관함 열기", "보관함", list(choices), 0, False)
        if accepted:
            try:
                self.switch_archive(choices[choice])
            except (OSError, sqlite3.Error) as exc:
                QMessageBox.warning(self, "복원 보관함 열기", str(exc))

    def archive_queue_settings(self, path):
        if path == self.data:
            return self.settings
        return QSettings(str(path / "work-queue.ini"), QSettings.Format.IniFormat)

    def switch_archive(self, path):
        repo = ArchiveRepository(path / "archive.db")
        self.chat_repeat_timer.stop()
        self.repo = repo
        self.archive_root = path
        self.queue_settings = self.archive_queue_settings(path)
        self.restore_chat_repeat()
        self.archive_label.setText("기본 보관함" if path == self.data else "복원 보관함")
        self.settings.setValue("restored_archive", "" if path == self.data else path.name)
        self.settings.sync()
        self.photo_page = 0
        self.refresh()

    def run_probe(self):
        result = probe()
        self.status.setText(result.detail)

    def prepare_chat_capture(self):
        if self.chat_capture_timer.isActive():
            self.chat_capture_timer.stop()
            self.status.setText("채팅 원문 수집 요청을 취소했습니다.")
            return
        if (self.chat_capture_job is not None or self.viewer_job is not None
                or self.viewer_timer.isActive() or self.drawer_timer.isActive()):
            self.status.setText("진행 중인 카카오톡 작업을 먼저 완료하세요.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("카카오톡 대화 수집")
        form = QFormLayout(dialog)
        room = QLineEdit(self.settings.value("chat_import_room", "", type=str))
        first = QLineEdit()
        last = QLineEdit()
        repeat = QSpinBox()
        repeat.setRange(0, 1440)
        repeat.setSpecialValueText("한 번만 수집")
        repeat.setSuffix("분마다")
        repeat.setValue(self.chat_repeat_timer.interval() // 60000 if self.chat_repeat_timer.isActive() else 0)
        form.addRow("채팅방 이름", room)
        form.addRow("시작일 (YYYY-MM-DD)", first)
        form.addRow("종료일 (YYYY-MM-DD)", last)
        form.addRow("반복 간격", repeat)
        hint = QLabel("대상 카카오톡 채팅창을 열어 두세요. 날짜 칸을 비워 두면 전체 대화를 보관합니다.")
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("수집 시작")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if not dialog.exec():
            return
        name = room.text().strip()
        try:
            start = date.fromisoformat(first.text().strip()) if first.text().strip() else date.min
            end = date.fromisoformat(last.text().strip()) if last.text().strip() else date.max
            if not name or start > end:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "카카오톡 대화 수집", "채팅방 이름과 날짜 범위를 확인하세요.")
            return
        self.chat_capture_scope = name, start, end
        self.queue_settings.setValue("chat_repeat", json.dumps([name, start.isoformat(), end.isoformat(), repeat.value()]))
        self.queue_settings.sync()
        self.restore_chat_repeat()
        self.status.setText("5초 뒤 대상 채팅방의 대화를 수집합니다.")
        self.chat_capture_timer.start(5000)

    def restore_chat_repeat(self):
        self.chat_repeat_timer.stop()
        try:
            room, first, last, minutes = json.loads(self.queue_settings.value("chat_repeat", "[]", type=str))
            if not isinstance(room, str) or not room or type(minutes) is not int or not 1 <= minutes <= 1440:
                return
            start, end = date.fromisoformat(first), date.fromisoformat(last)
            if start > end:
                return
        except (TypeError, ValueError):
            return
        self.chat_repeat_scope = room, start, end
        self.chat_repeat_timer.start(minutes * 60000)

    def repeat_chat_capture(self):
        if (self.chat_capture_job is not None or self.chat_capture_timer.isActive()
                or self.viewer_job is not None or self.viewer_timer.isActive() or self.drawer_timer.isActive()
                or self.analysis_job is not None or self.chat_batch is not None or QApplication.activeModalWidget()):
            return
        self.chat_capture_scope = self.chat_repeat_scope
        self.start_chat_capture()

    def start_chat_capture(self):
        self.chat_capture_job = ChatCaptureJob(self, self.chat_capture_scope)
        self.chat_capture_job.succeeded.connect(self.report_chat_capture)
        self.chat_capture_job.failed.connect(self.status.setText)
        self.chat_capture_job.finished.connect(self.finish_chat_capture)
        self.chat_capture_job.start()

    def report_chat_capture(self, saved, skipped):
        self.settings.setValue("chat_import_room", self.chat_capture_scope[0])
        self.refresh()
        self.status.setText(f"대화 보관 {saved}건 · 이미 저장됨 {skipped}건")

    def finish_chat_capture(self):
        self.chat_capture_job.deleteLater()
        self.chat_capture_job = None

    def prepare_viewer_download(self):
        if self.viewer_job is not None:
            self.viewer_job.requestInterruption()
            return
        if self.viewer_timer.isActive():
            self.viewer_timer.stop()
            self.status.setText("사진 다운로드 요청을 취소했습니다.")
            return
        if (self.drawer_timer.isActive() or self.analysis_job is not None or self.chat_batch is not None
                or self.chat_capture_timer.isActive() or self.chat_capture_job is not None):
            self.status.setText("진행 중인 작업을 먼저 완료하세요.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("카카오톡 날짜별 다운로드")
        form = QFormLayout(dialog)
        today = date.today().isoformat()
        room = QLineEdit(self.settings.value("viewer_room", "", type=str))
        first = QLineEdit(self.settings.value("viewer_first", today, type=str))
        last = QLineEdit(self.settings.value("viewer_last", today, type=str))
        form.addRow("채팅방 이름", room)
        form.addRow("시작일 (YYYY-MM-DD)", first)
        form.addRow("종료일 (YYYY-MM-DD)", last)
        hint = QLabel("카카오톡에서 대상 방의 최신 사진을 열어 두세요. 시작 후 5초 안에 사진 뷰어를 "
                      "앞에 두면 이전 사진으로 이동하며 지정 기간만 보관합니다.")
        hint.setWordWrap(True)
        form.addRow(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("전체 기간 시작")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        resume = buttons.addButton("마지막 날짜부터 이어받기", QDialogButtonBox.ButtonRole.ActionRole)
        resume.setEnabled(bool(self.queue_settings.value("viewer_saved_date", "", type=str)))
        resume.clicked.connect(lambda: dialog.done(2))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        result = dialog.exec()
        if not result:
            return
        try:
            start, end = date.fromisoformat(first.text()), date.fromisoformat(last.text())
            if not room.text().strip() or start > end:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "날짜별 다운로드", "채팅방 이름과 시작일·종료일을 확인하세요.")
            return
        name = room.text().strip()
        scope_key = json.dumps([name, start.isoformat(), end.isoformat()])
        download_end = end
        if result == 2:
            try:
                if self.queue_settings.value("viewer_saved_scope", "", type=str) != scope_key:
                    raise ValueError
                download_end = date.fromisoformat(self.queue_settings.value("viewer_saved_date", "", type=str))
                if not start <= download_end <= end:
                    raise ValueError
            except ValueError:
                QMessageBox.information(self, "사진 다운로드 이어받기", "이 방과 날짜 범위에 이어받을 기록이 없습니다.")
                return
        for key, value in (("room", name), ("first", start.isoformat()), ("last", end.isoformat())):
            self.settings.setValue(f"viewer_{key}", value)
        self.settings.sync()
        self.viewer_scope_key = scope_key
        self.viewer_scope = name, start, download_end
        self.viewer_resume = result == 2
        self.status.setText(f"{download_end}부터 이전 사진을 확인합니다. 5초 안에 사진 뷰어를 앞에 두세요.")
        self.viewer_timer.start(5000)

    def start_viewer_download(self):
        self.viewer_archived_ids = {}
        if self.queue_settings.value("viewer_saved_scope", "", type=str) == self.viewer_scope_key:
            try:
                saved = json.loads(self.queue_settings.value("viewer_saved_ids", "[]", type=str))
                if isinstance(saved, list):
                    self.viewer_archived_ids = dict.fromkeys(item for item in saved if type(item) is int)
            except ValueError:
                pass
        self.viewer_job = ViewerDownloadJob(self, *self.viewer_scope, resume=self.viewer_resume)
        self.viewer_job.progress.connect(lambda count: self.status.setText(f"날짜별 사진 보관 {count}건"))
        self.viewer_job.archived.connect(self.record_viewer_photo)
        self.viewer_job.report.connect(self.report_viewer_download)
        self.viewer_job.finished.connect(self.finish_viewer_download)
        self.viewer_job.start()

    def record_viewer_photo(self, item_id, day):
        self.viewer_archived_ids[item_id] = None
        saved = json.dumps(list(self.viewer_archived_ids))
        self.queue_settings.setValue("viewer_saved_scope", self.viewer_scope_key)
        self.queue_settings.setValue("viewer_saved_date", day)
        self.queue_settings.setValue("viewer_saved_ids", saved)
        self.queue_settings.setValue("photo_batch_pending_ids", saved)
        self.queue_settings.sync()

    def report_viewer_download(self, message, ids):
        if ids:
            self.refresh()
        self.status.setText(f"확인·보관 {len(ids)}건 · {message}")

    def finish_viewer_download(self):
        self.viewer_job.deleteLater()
        self.viewer_job = None

    def prepare_drawer_selection(self):
        if (self.viewer_job is not None or self.viewer_timer.isActive()
                or self.chat_capture_timer.isActive() or self.chat_capture_job is not None):
            self.status.setText("진행 중인 카카오톡 작업을 먼저 완료하세요.")
            return
        if self.drawer_timer.isActive():
            self.drawer_timer.stop()
            self.status.setText("서랍 선택 요청을 취소했습니다.")
            return
        additional, accepted = QInputDialog.getInt(
            self, "카카오톡 서랍 연속 선택",
            "사진·동영상 서랍에서 대상 방과 시작 위치를 확인하세요.\n"
            "확인 후 5초 안에 첫 사진을 한 번 클릭하면 선택을 확장하고 저장을 요청합니다.\n"
            "추가할 항목 수 (사진 묶음 하나는 항목 한 개):", 5, 1, 30,
        )
        if accepted:
            self.drawer_steps = additional
            self.status.setText("5초 안에 카카오톡 채팅방 서랍을 앞에 두세요. 버튼을 다시 누르면 취소합니다.")
            self.drawer_timer.start(5000)

    def run_drawer_selection(self):
        try:
            sent = expand_drawer_selection(self.drawer_steps, download=True)
        except Exception:
            self.status.setText("서랍 선택을 실행하지 못했습니다.")
            return
        if not sent:
            self.status.setText("앞에 열린 카카오톡 채팅방 서랍을 확인하지 못했습니다.")
            return
        if sent < self.drawer_steps:
            self.status.setText("서랍의 포커스가 바뀌어 선택을 중단했습니다.")
            return
        self.status.setText("카카오톡에 저장을 요청했습니다. 서랍의 저장 결과에서 성공·실패 수를 확인하세요.")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("KakaoWorkArchive")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

