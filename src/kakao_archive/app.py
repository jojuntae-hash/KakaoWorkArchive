import sys
import shutil
import sqlite3
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QThread, Signal
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMainWindow, QPushButton,
                               QRadioButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QLineEdit, QMessageBox, QPlainTextEdit,
                               QSpinBox, QAbstractItemView)

from .kakao_probe import probe
from .models import ArchiveItem, EvidenceStatus
from .storage import ArchiveRepository
from .analysis import ACCOUNT, SERVICE, AnalysisResult, analyze_text, credentials, failure_message


STYLE = """
QMainWindow { background:#F4F8FA; color:#2F485C; }
QFrame#sidebar { background:#152D3D; border:none; }
QLabel#brand { color:white; font-size:20px; font-weight:700; padding:18px 12px; }
QPushButton#nav { color:#CBD5E1; text-align:left; padding:12px 18px; border:0; border-radius:8px; }
QPushButton#nav:hover { background:#20495B; color:white; }
QLabel#heading { font-size:24px; font-weight:700; color:#20495B; }
QFrame#card { background:white; border:1px solid #DFE7ED; border-radius:10px; }
QLabel#metric { font-size:26px; font-weight:700; color:#1E8084; }
QPushButton#primary { background:#1E8084; color:white; border:0; border-radius:7px; padding:11px 18px; font-weight:600; }
QPushButton#primary:hover { background:#176B70; }
QTableWidget { background:white; border:1px solid #DFE7ED; border-radius:9px; gridline-color:#EDF2F5; }
QHeaderView::section { background:#EDF3F7; color:#7890A1; padding:9px; border:0; border-bottom:1px solid #DFE7ED; }
"""

THEMES = {
    "QUIET DESK": ("#E8E9E2", "#303A30", "#526848", "#DFE2D7"),
    "GRID ERP": ("#F2F4F6", "#26323C", "#354655", "#DCE1E6"),
    "COLOR BLOCK": ("#F3EFDF", "#FFDC39", "#2855E7", "#242424"),
    "기존 디자인": ("#F4F8FA", "#152D3D", "#1E8084", "#DFE7ED"),
}
STATUS = dict(zip(EvidenceStatus, ("사실", "추정", "확인 필요")))


class AnalysisJob(QThread):
    succeeded = Signal(int, str)
    failed = Signal(str)

    def __init__(self, item, parent):
        super().__init__(parent)
        self.item_id = item["id"]
        self.title = item["title"]
        self.content = item["content"]

    def run(self):
        try:
            key = credentials().get_password(SERVICE, ACCOUNT)
            if not key:
                raise ValueError("API 키가 없습니다.")
            result = analyze_text(key, self.title, self.content)
        except Exception as exc:
            self.failed.emit(failure_message(exc))
        else:
            self.succeeded.emit(self.item_id, result.model_dump_json())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("WORK ARCHIVE | 카카오톡 업무자료")
        self.resize(1240, 780)
        self.data = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        self.repo = ArchiveRepository(self.data / "archive.db")
        self.settings = QSettings("WorkArchive", "Appearance")
        self.analysis_job = None
        self.default_originals = self.data / "originals"
        root = QWidget(); layout = QHBoxLayout(root); layout.setContentsMargins(0,0,0,0); layout.setSpacing(0)
        sidebar = QFrame(); sidebar.setObjectName("sidebar"); sidebar.setFixedWidth(220)
        nav = QVBoxLayout(sidebar); brand = QLabel("WORK ARCHIVE"); brand.setObjectName("brand"); nav.addWidget(brand)
        for label, action in (("직접 추가", self.add_item), ("받은 파일 가져오기", self.import_files),
                              ("지정 폴더 확인", self.scan_inbox), ("가져올 폴더 설정", self.choose_inbox),
                              ("사진·첨부 저장 위치", self.choose_storage),
                              ("OpenAI API 키 설정", self.configure_api_key),
                              ("화면 설정", self.appearance)):
            button = QPushButton(label)
            button.setObjectName("nav")
            button.clicked.connect(action)
            nav.addWidget(button)
        nav.addStretch(); layout.addWidget(sidebar)
        body = QWidget(); content = QVBoxLayout(body); content.setContentsMargins(28,24,28,24); content.setSpacing(18)
        top = QHBoxLayout(); heading = QLabel("업무자료 통합관리"); heading.setObjectName("heading"); top.addWidget(heading); top.addStretch()
        collect = QPushButton("카카오톡 수집 가능성 확인"); collect.setObjectName("primary"); collect.clicked.connect(self.run_probe); top.addWidget(collect); content.addLayout(top)
        cards = QHBoxLayout()
        self.metrics = []
        for label, value in (("최근 자료", "0"), ("확인 필요", "0"), ("첨부 자료", "0"), ("AI 분석", "수동 실행")):
            card = QFrame(); card.setObjectName("card"); c = QVBoxLayout(card); c.addWidget(QLabel(label)); m = QLabel(value); m.setObjectName("metric"); c.addWidget(m); cards.addWidget(card)
            self.metrics.append(m)
        content.addLayout(cards)
        self.status = QLabel("자동 수집은 선행 검증을 통과하기 전까지 비활성화됩니다."); content.addWidget(self.status)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["등록 시각 (UTC)", "제목", "판정", "첨부", "내용"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellDoubleClicked.connect(self.show_item)
        content.addWidget(self.table, 1)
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
        QLabel#brand {{ color:{nav_text}; font-size:{20 * self.scale / 100:.1f}px; }}
        QLabel#heading {{ font-size:{24 * self.scale / 100:.1f}px; }}
        QLabel#metric {{ font-size:{26 * self.scale / 100:.1f}px; }}
        QPushButton#nav {{ color:{nav_text}; padding:{12 * self.scale / 100:.1f}px 18px; }}
        """
        QApplication.instance().setStyleSheet(style)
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
        self.rows = self.repo.recent()
        self.table.setRowCount(len(self.rows))
        for index, row in enumerate(self.rows):
            attachment = Path(row["original_path"]).name if row["original_path"] else ""
            values = (row["created_at"], row["title"], STATUS[EvidenceStatus(row["evidence_status"])], attachment, row["content"])
            for column, value in enumerate(values):
                self.table.setItem(index, column, QTableWidgetItem(value))
        for label, count in zip(self.metrics, (len(self.rows), sum(r["evidence_status"] == "needs_review" for r in self.rows),
                                             sum(bool(r["original_path"]) for r in self.rows))):
            label.setText(str(count))
        for column in range(4):
            self.table.resizeColumnToContents(column)

    def show_item(self, index, _column):
        row = self.rows[index]
        dialog = QMessageBox(self)
        dialog.setWindowTitle("자료 상세")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(row["title"])
        dialog.setInformativeText(row["content"])
        if row["original_path"]:
            dialog.setDetailedText(str(self.data / row["original_path"]))
        dialog.addButton(QMessageBox.StandardButton.Close)
        analyze = dialog.addButton("GPT 분석", QMessageBox.ButtonRole.ActionRole)
        analyze.setEnabled(bool(row["content"].strip()) and self.analysis_job is None)
        saved = self.repo.get_analysis(row["id"])
        result_button = None
        if saved:
            result_button = dialog.addButton("저장된 분석 보기", QMessageBox.ButtonRole.ActionRole)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked == analyze:
            self.start_analysis(row)
        elif result_button is not None and clicked == result_button:
            self.show_analysis(saved)

    def configure_api_key(self):
        try:
            vault = credentials()
            has_key = bool(vault.get_password(SERVICE, ACCOUNT))
        except Exception:
            QMessageBox.warning(self, "API 키 설정", "Windows 자격 증명 관리자에 접근할 수 없습니다.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("OpenAI API 키 설정")
        form = QFormLayout(dialog)
        form.addRow(QLabel("API 키가 저장되어 있습니다." if has_key else "저장된 API 키가 없습니다."))
        entry = QLineEdit()
        entry.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("새 API 키", entry)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(False)
        entry.textChanged.connect(lambda value: buttons.button(
            QDialogButtonBox.StandardButton.Save).setEnabled(bool(value.strip())))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if has_key:
            remove = buttons.addButton("저장된 키 삭제", QDialogButtonBox.ButtonRole.ActionRole)
            remove.clicked.connect(lambda: dialog.done(2))
        form.addRow(buttons)
        action = dialog.exec()
        try:
            if action == QDialog.DialogCode.Accepted:
                vault.set_password(SERVICE, ACCOUNT, entry.text().strip())
                self.status.setText("OpenAI API 키를 Windows 자격 증명 관리자에 저장했습니다.")
            elif action == 2:
                vault.delete_password(SERVICE, ACCOUNT)
                self.status.setText("저장된 OpenAI API 키를 삭제했습니다.")
        except Exception:
            QMessageBox.warning(self, "API 키 설정", "API 키 설정을 변경할 수 없습니다.")
        finally:
            entry.clear()

    def start_analysis(self, row):
        if self.analysis_job is not None or not row["content"].strip():
            return
        confirmation = QMessageBox(self)
        confirmation.setWindowTitle("OpenAI 전송 확인")
        confirmation.setTextFormat(Qt.TextFormat.PlainText)
        confirmation.setText(
            f'“{row["title"]}”의 제목과 본문({len(row["content"]):,}자)을 OpenAI에 전송합니다.\n'
            "첨부파일은 제외됩니다. API 사용료가 발생할 수 있습니다."
        )
        confirmation.setDetailedText(f'{row["title"]}\n\n{row["content"]}')
        confirmation.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
        confirmation.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if confirmation.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            has_key = bool(credentials().get_password(SERVICE, ACCOUNT))
        except Exception:
            has_key = False
        if not has_key:
            QMessageBox.warning(self, "GPT 분석", "OpenAI API 키 설정에서 키를 등록한 뒤 다시 실행하세요.")
            return
        job = AnalysisJob(row, self)
        self.analysis_job = job
        job.succeeded.connect(self.save_analysis)
        job.failed.connect(self.analysis_failed)
        job.finished.connect(self.analysis_finished)
        self.status.setText("GPT 분석 중…")
        job.start()

    def analysis_failed(self, message):
        self.status.setText("GPT 분석 실패")
        QMessageBox.warning(self, "GPT 분석", message)

    def analysis_finished(self):
        self.analysis_job.deleteLater()
        self.analysis_job = None

    def save_analysis(self, item_id, result):
        try:
            self.repo.save_analysis(item_id, result)
        except sqlite3.Error:
            self.status.setText("GPT 분석 결과 저장 실패")
            QMessageBox.warning(self, "GPT 분석", "결과를 로컬 DB에 저장하지 못했습니다.")
        else:
            self.status.setText("GPT 분석 결과를 저장했습니다.")
        self.show_analysis(result)

    def show_analysis(self, result):
        data = AnalysisResult.model_validate_json(result)
        dialog = QDialog(self)
        dialog.setWindowTitle("GPT 분석 결과 · 검토 필요")
        dialog.resize(620, 440)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        evidence = "\n".join(data.evidence) or "없음"
        review = "\n".join(data.needs_review) or "없음"
        text.setPlainText(
            f"분류: {data.category}\n모델 신뢰도: {data.confidence}/100\n\n"
            f"요약\n{data.summary}\n\n원문 근거\n{evidence}\n\n확인 필요\n{review}"
        )
        layout.addWidget(text)
        dialog.exec()

    def closeEvent(self, event):
        if self.analysis_job is not None:
            self.status.setText("GPT 분석이 끝난 뒤 창을 닫을 수 있습니다.")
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
                    folder = self.originals / uuid4().hex
                    folder.mkdir(parents=True)
                    destination = folder / selected.name
                    shutil.copyfile(selected, destination)
                self.repo.add(ArchiveItem("manual", title.text().strip(), content.toPlainText(),
                                          EvidenceStatus(verdict.currentData()), str(destination) if destination else None))
            except Exception as exc:
                if destination:
                    destination.unlink(missing_ok=True)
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
        configured = self.settings.value("originals", "", type=str)
        return Path(configured) if configured else self.default_originals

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
            self.settings.setValue("originals", path)
        elif dialog.clickedButton() == reset:
            self.settings.remove("originals")
        else:
            return
        self.status.setText(f"새 사진·첨부 저장 위치: {self.originals}")

    def import_files(self):
        filenames, _ = QFileDialog.getOpenFileNames(self, "카카오톡에서 내려받은 파일 선택")
        self.import_paths([Path(name) for name in filenames])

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

    def run_probe(self):
        result = probe()
        self.status.setText(result.detail)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("KakaoWorkArchive")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

