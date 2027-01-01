"""FCPSubtitler 메인 윈도우 (드래그 앤 드롭, FCP 타이틀, 프리셋 매니저, 비교·편집기)."""

from __future__ import annotations

import platform
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from fcp_subtitler import __version__
from fcp_subtitler.core.audio import (
    STANDARD_FPS,
    SUPPORTED_MEDIA_EXTENSIONS,
    detect_fps,
    find_ffprobe,
)
from fcp_subtitler.core.fcpxml_builder import open_in_final_cut_pro
from fcp_subtitler.core.models import (
    GlossaryEntry,
    MotiTemplateInfo,
    PipelineResult,
    SubtitleProfile,
)
from fcp_subtitler.core.pipeline import reexport_from_segments
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.ui.settings_dialog import SettingsDialog
from fcp_subtitler.ui.subtitle_table import SubtitleCompareTable
from fcp_subtitler.ui.tools_dialog import ToolsDialog
from fcp_subtitler.ui.worker import PipelineWorker, TemplateScanWorker

STT_ENGINE_OPTIONS: list[tuple[str, str]] = [
    ("groq", "Groq Whisper (클라우드 · 최고 정확도)"),
    ("tinyasr", "TinyASR (오프라인 · 무료 · 36MB)"),
]

LANGUAGE_OPTIONS: list[tuple[str, str]] = [
    ("ko", "한국어 (Korean)"),
    ("en", "영어 (English)"),
    ("ja", "일본어 (Japanese)"),
    ("zh", "중국어 (Chinese)"),
    ("auto", "자동 감지 (Auto Detect)"),
]

MODE_KO_LABELS = {
    "standard": "표준",
    "word": "단어별",
    "smart": "스마트",
    "timeline": "타임라인",
}


def build_status_summary_tooltip(profile: SubtitleProfile, template_name: str = "Basic Title") -> str:
    """하단 `[i]` 아이콘에 표시할 현재 앱 설정 요약 툴팁 문자열을 생성한다."""
    arch = platform.machine() or "x86_64"
    sym_flag = "O" if profile.remove_symbols else "X"
    filler_flag = "O" if profile.remove_fillers else "X"
    mode_label = MODE_KO_LABELS.get(profile.split_mode, profile.split_mode)
    stt_label = (
        f"TinyASR 오프라인 ({profile.tinyasr_threads}스레드)"
        if profile.stt_engine == "tinyasr"
        else f"Groq ({profile.groq_model})"
    )
    return "\n".join(
        [
            f"프로세서 : {arch}",
            f"버전정보 : {__version__}",
            f"STT 엔진 : {stt_label}",
            f"교정 모델 : {profile.gemini_model}",
            f"FPS : {profile.fps}",
            f"문자 일괄 지우기 : {sym_flag}",
            f"추임새 제거 : {filler_flag}",
            f"자막 콘트롤 : {mode_label} ({profile.preset_name})",
            f"FCP 타이틀 : {template_name}",
        ]
    )


class DropZoneWidget(QFrame):
    """오디오/비디오 파일 드래그 앤 드롭 및 클릭 선택 위젯."""

    file_selected = Signal(Path)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("DropZone")
        self.setMinimumHeight(96)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel("오디오/비디오 파일을 여기로 끌어오거나 클릭하여 선택하세요")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setStyleSheet("font-size: 14px; font-weight: 600;")

        self.detail_label = QLabel("지원 형식: .mp3, .m4a, .wav, .flac, .mp4, .mov")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setObjectName("MutedLabel")

        layout.addWidget(self.title_label)
        layout.addWidget(self.detail_label)
        self._apply_style(hover=False)

    def _apply_style(self, *, hover: bool) -> None:
        self.setProperty("hover", "true" if hover else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def set_file_info(self, path: Path, detected_fps: str | None) -> None:
        size_mb = path.stat().st_size / (1024 * 1024)
        self.title_label.setText(f"🎵 {path.name}")
        fps_note = f"  |  감지 FPS: {detected_fps}" if detected_fps else ""
        self.detail_label.setText(f"{size_mb:.1f} MB{fps_note}  (클릭하여 다른 파일 선택)")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS:
                    self._apply_style(hover=True)
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: ARG002
        self._apply_style(hover=False)

    def dropEvent(self, event: QDropEvent) -> None:
        self._apply_style(hover=False)
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_file() and p.suffix.lower() in SUPPORTED_MEDIA_EXTENSIONS:
                self.file_selected.emit(p)
                event.acceptProposedAction()
                return
        event.ignore()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            exts = " ".join(f"*{ext}" for ext in sorted(SUPPORTED_MEDIA_EXTENSIONS))
            chosen, _ = QFileDialog.getOpenFileName(
                self, "오디오/비디오 파일 선택", "", f"Media Files ({exts})"
            )
            if chosen:
                self.file_selected.emit(Path(chosen))
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    """FCPSubtitler 메인 데스크톱 윈도우."""

    def __init__(
        self,
        settings_store: SettingsStore | None = None,
        secret_store: SecretStore | None = None,
        *,
        auto_scan_templates: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"FCP Subtitler v{__version__} — Intel Mac AI 자막 생성기")
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(840, max(640, avail.width() - 40)), min(780, int(avail.height() * 0.88)))
        else:
            self.resize(840, 760)

        self._settings_store = settings_store or SettingsStore()
        self._secret_store = secret_store or SecretStore()
        self._profile: SubtitleProfile = self._settings_store.load_profile()
        self._glossary: list[GlossaryEntry] = self._settings_store.load_glossary()
        self._templates: list[MotiTemplateInfo] = []
        self._selected_file: Path | None = None
        self._last_result: PipelineResult | None = None
        self._has_unsaved_edits = False

        self._pipeline_worker: PipelineWorker | None = None
        self._scan_worker: TemplateScanWorker | None = None
        self._start_time = 0.0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(500)
        self._elapsed_timer.timeout.connect(self._update_elapsed_label)

        self._build_ui()
        self._apply_profile_to_form()
        self._refresh_preset_combo()
        self._refresh_info_tooltip()

        if auto_scan_templates:
            self.refresh_templates()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer_layout = QVBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer_layout.addWidget(self.scroll_area, 1)

        content = QWidget()
        self.scroll_area.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 18, 24, 14)
        root.setSpacing(12)

        # 헤더
        header = QLabel("Final Cut Pro AI 자막 생성")
        header.setObjectName("AppTitle")
        sub = QLabel("Groq Whisper · TinyASR 오프라인 STT · Gemini 문맥 교정 · 로컬 FCP 타이틀(.moti)")
        sub.setObjectName("AppSubtitle")
        root.addWidget(header)
        root.addWidget(sub)

        # 드롭존
        self.drop_zone = DropZoneWidget()
        self.drop_zone.file_selected.connect(self.set_selected_file)
        root.addWidget(self.drop_zone)

        # 프리셋 매니저 바
        preset_group = QGroupBox("프리셋 매니저 (자막 규칙 + FCP 타이틀 템플릿)")
        preset_row = QHBoxLayout(preset_group)
        self.preset_combo = QComboBox()
        self.preset_load_btn = QPushButton("불러오기")
        self.preset_save_btn = QPushButton("저장")
        self.preset_dup_btn = QPushButton("복제")
        self.preset_del_btn = QPushButton("삭제")
        self.preset_load_btn.clicked.connect(self._on_load_preset)
        self.preset_save_btn.clicked.connect(self._on_save_preset)
        self.preset_dup_btn.clicked.connect(self._on_duplicate_preset)
        self.preset_del_btn.clicked.connect(self._on_delete_preset)
        preset_row.addWidget(self.preset_combo, 1)
        preset_row.addWidget(self.preset_load_btn)
        preset_row.addWidget(self.preset_save_btn)
        preset_row.addWidget(self.preset_dup_btn)
        preset_row.addWidget(self.preset_del_btn)
        root.addWidget(preset_group)

        # 핵심 옵션 폼
        form_group = QGroupBox("작업 설정")
        form = QFormLayout(form_group)

        self.stt_engine_combo = QComboBox()
        for engine_key, engine_label in STT_ENGINE_OPTIONS:
            self.stt_engine_combo.addItem(engine_label, engine_key)
        self.stt_engine_combo.currentIndexChanged.connect(self._on_form_option_changed)
        form.addRow("STT 엔진:", self.stt_engine_combo)

        self.fps_combo = QComboBox()
        for fps in STANDARD_FPS:
            self.fps_combo.addItem(fps, fps)
        self.fps_combo.currentTextChanged.connect(self._on_form_option_changed)
        form.addRow("프레임 레이트 (FPS):", self.fps_combo)

        self.language_combo = QComboBox()
        for code, label in LANGUAGE_OPTIONS:
            self.language_combo.addItem(label, code)
        self.language_combo.currentIndexChanged.connect(self._on_form_option_changed)
        form.addRow("언어 (Language):", self.language_combo)

        tpl_row = QHBoxLayout()
        self.template_combo = QComboBox()
        self.template_combo.addItem("기본 Basic Title (내장 폴백)", "")
        self.template_combo.currentIndexChanged.connect(self._on_form_option_changed)
        self.refresh_tpl_btn = QPushButton("새로고침")
        self.refresh_tpl_btn.clicked.connect(self.refresh_templates)
        tpl_row.addWidget(self.template_combo, 1)
        tpl_row.addWidget(self.refresh_tpl_btn)
        form.addRow("FCP 타이틀 템플릿:", tpl_row)

        self.raw_only_check = QCheckBox("Gemini 교정 건너뛰기 (Groq 원본만 빠르게 추출)")
        form.addRow("", self.raw_only_check)
        root.addWidget(form_group)

        # 실행 & 진행률 영역
        run_row = QHBoxLayout()
        self.generate_btn = QPushButton("자막 생성하기")
        self.generate_btn.setMinimumHeight(38)
        self.generate_btn.setEnabled(False)
        self.generate_btn.setProperty("variant", "primary")
        self.generate_btn.clicked.connect(self.start_generation)

        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.setMinimumHeight(38)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_generation)

        run_row.addWidget(self.generate_btn, 1)
        run_row.addWidget(self.cancel_btn)
        root.addLayout(run_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        root.addWidget(self.progress_bar)

        status_row = QHBoxLayout()
        self.status_label = QLabel("준비 완료 — 오디오 파일을 선택해 주세요.")
        self.elapsed_label = QLabel("")
        self.elapsed_label.setObjectName("MutedLabel")
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.elapsed_label)
        root.addLayout(status_row)

        # 결과 비교·편집기 및 내보내기 영역
        self.result_group = QGroupBox("완료된 결과 — 원본 vs 교정본 비교·편집")
        res_layout = QVBoxLayout(self.result_group)

        self.subtitle_table = SubtitleCompareTable()
        self.subtitle_table.setMinimumHeight(220)
        self.subtitle_table.segments_edited.connect(self._on_table_edited)
        res_layout.addWidget(self.subtitle_table, 1)

        reexport_row = QHBoxLayout()
        self.reapply_btn = QPushButton("규칙·템플릿 즉시 재적용 (API 미호출)")
        self.reapply_btn.clicked.connect(self.reapply_rules_and_template)
        self.save_edits_btn = QPushButton("편집 내용 저장")
        self.save_edits_btn.setEnabled(False)
        self.save_edits_btn.clicked.connect(self.save_table_edits)
        reexport_row.addWidget(self.reapply_btn, 1)
        reexport_row.addWidget(self.save_edits_btn)
        res_layout.addLayout(reexport_row)

        export_row = QHBoxLayout()
        self.open_srt_btn = QPushButton("SRT 열기")
        self.open_txt_btn = QPushButton("TXT 열기")
        self.open_fcpxml_btn = QPushButton("FCPXML 열기")
        self.reveal_folder_btn = QPushButton("폴더에서 보기")
        self.open_srt_btn.clicked.connect(lambda: self._reveal_result_file("srt"))
        self.open_txt_btn.clicked.connect(lambda: self._reveal_result_file("txt"))
        self.open_fcpxml_btn.clicked.connect(lambda: self._reveal_result_file("fcpxml"))
        self.reveal_folder_btn.clicked.connect(lambda: self._reveal_result_file("folder"))
        for b in (self.open_srt_btn, self.open_txt_btn, self.open_fcpxml_btn, self.reveal_folder_btn):
            export_row.addWidget(b)
        res_layout.addLayout(export_row)

        self.open_fcp_btn = QPushButton("Final Cut Pro에서 자막 확인하기")
        self.open_fcp_btn.setMinimumHeight(36)
        self.open_fcp_btn.setProperty("variant", "accent-dark")
        self.open_fcp_btn.clicked.connect(self._open_result_in_fcp)
        res_layout.addWidget(self.open_fcp_btn)

        self.result_group.setVisible(False)
        root.addWidget(self.result_group, 1)
        root.addStretch(0)

        # 하단 유틸리티 바 (스크롤 영역 밖에 고정되어 항상 잘리지 않음)
        bottom_container = QWidget()
        bottom_bar = QHBoxLayout(bottom_container)
        bottom_bar.setContentsMargins(24, 8, 24, 12)
        self.settings_btn = QPushButton("설정")
        self.settings_btn.setProperty("variant", "subtle")
        self.settings_btn.clicked.connect(self.open_settings_dialog)
        self.tools_btn = QPushButton("고급 도구")
        self.tools_btn.setProperty("variant", "subtle")
        self.tools_btn.clicked.connect(self.open_tools_dialog)
        self.info_badge = QLabel("i")
        self.info_badge.setObjectName("InfoBadge")
        bottom_bar.addWidget(self.settings_btn)
        bottom_bar.addWidget(self.tools_btn)
        bottom_bar.addStretch(1)
        bottom_bar.addWidget(self.info_badge)
        outer_layout.addWidget(bottom_container)

    def _apply_profile_to_form(self) -> None:
        self.stt_engine_combo.blockSignals(True)
        self.fps_combo.blockSignals(True)
        self.language_combo.blockSignals(True)
        self.template_combo.blockSignals(True)
        try:
            eng_idx = self.stt_engine_combo.findData(self._profile.stt_engine)
            if eng_idx >= 0:
                self.stt_engine_combo.setCurrentIndex(eng_idx)
            self.fps_combo.setCurrentText(self._profile.fps)
            lang_idx = self.language_combo.findData(self._profile.language)
            if lang_idx >= 0:
                self.language_combo.setCurrentIndex(lang_idx)
            saved_tpl = self._profile.selected_template_path
            matched = 0
            for idx in range(1, self.template_combo.count()):
                if saved_tpl and self.template_combo.itemData(idx) == saved_tpl:
                    matched = idx
                    break
            self.template_combo.setCurrentIndex(matched)
        finally:
            self.stt_engine_combo.blockSignals(False)
            self.fps_combo.blockSignals(False)
            self.language_combo.blockSignals(False)
            self.template_combo.blockSignals(False)

    def _refresh_preset_combo(self, select_name: str | None = None) -> None:
        names = self._settings_store.list_presets()
        self.preset_combo.blockSignals(True)
        try:
            self.preset_combo.clear()
            if names:
                self.preset_combo.addItems(names)
                if select_name and select_name in names:
                    self.preset_combo.setCurrentText(select_name)
        finally:
            self.preset_combo.blockSignals(False)
        has_presets = bool(names)
        self.preset_load_btn.setEnabled(has_presets)
        self.preset_dup_btn.setEnabled(has_presets)
        self.preset_del_btn.setEnabled(has_presets)

    def save_named_preset(self, name: str) -> None:
        clean = name.strip()
        if not clean:
            return
        self._profile = self._profile.model_copy(update={"preset_name": clean})
        self._settings_store.save_preset(clean, self._profile)
        self._settings_store.save_profile(self._profile)
        self._refresh_preset_combo(select_name=clean)
        self._refresh_info_tooltip()
        self.status_label.setText(f"프리셋 저장됨: {clean}")

    def load_named_preset(self, name: str) -> bool:
        loaded = self._settings_store.load_preset(name)
        if loaded is None:
            return False
        self._profile = loaded
        self._settings_store.save_profile(self._profile)
        self._apply_profile_to_form()
        self._refresh_info_tooltip()
        self.status_label.setText(f"프리셋 불러옴: {name}")
        return True

    def delete_named_preset(self, name: str) -> bool:
        deleted = self._settings_store.delete_preset(name)
        if deleted:
            self._refresh_preset_combo()
            self.status_label.setText(f"프리셋 삭제됨: {name}")
        return deleted

    def _on_save_preset(self) -> None:
        default_name = self.preset_combo.currentText() or self._profile.preset_name
        name, ok = QInputDialog.getText(self, "프리셋 저장", "프리셋 이름:", text=default_name)
        if ok and name.strip():
            self.save_named_preset(name)

    def _on_load_preset(self) -> None:
        name = self.preset_combo.currentText().strip()
        if name:
            self.load_named_preset(name)

    def _on_duplicate_preset(self) -> None:
        src = self.preset_combo.currentText().strip()
        if not src:
            return
        name, ok = QInputDialog.getText(
            self, "프리셋 복제", "새 프리셋 이름:", text=f"{src} 복사본"
        )
        if ok and name.strip():
            base = self._settings_store.load_preset(src) or self._profile
            self._profile = base.model_copy(update={"preset_name": name.strip()})
            self._settings_store.save_preset(name.strip(), self._profile)
            self._refresh_preset_combo(select_name=name.strip())
            self.status_label.setText(f"프리셋 복제됨: {name.strip()}")

    def _on_delete_preset(self) -> None:
        name = self.preset_combo.currentText().strip()
        if not name:
            return
        reply = QMessageBox.question(
            self,
            "프리셋 삭제",
            f"'{name}' 프리셋을 삭제하시겠습니까?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.delete_named_preset(name)

    def _on_form_option_changed(self) -> None:
        self._profile = self._profile.model_copy(
            update={
                "stt_engine": str(self.stt_engine_combo.currentData() or "groq"),
                "fps": self.fps_combo.currentText(),
                "language": str(self.language_combo.currentData() or "ko"),
                "selected_template_path": str(self.template_combo.currentData() or ""),
            }
        )
        self._settings_store.save_profile(self._profile)
        self._refresh_info_tooltip()

    def _current_template_label(self) -> str:
        return self.template_combo.currentText() or "기본 Basic Title"

    def _refresh_info_tooltip(self) -> None:
        tip = build_status_summary_tooltip(self._profile, self._current_template_label())
        self.info_badge.setToolTip(tip)

    def set_selected_file(self, path: Path) -> None:
        self._selected_file = path
        ffprobe = find_ffprobe(self._profile.ffmpeg_path)
        detected = detect_fps(path, ffprobe_path=ffprobe)
        if detected:
            self.fps_combo.setCurrentText(detected)
        self.drop_zone.set_file_info(path, detected)
        self.generate_btn.setEnabled(True)
        self.status_label.setText(f"선택됨: {path.name}")

    def refresh_templates(self) -> None:
        if self._scan_worker and self._scan_worker.isRunning():
            return
        self.refresh_tpl_btn.setEnabled(False)
        self._scan_worker = TemplateScanWorker(parent=self)
        self._scan_worker.templates_loaded.connect(self._on_templates_loaded)
        self._scan_worker.start()

    def _on_templates_loaded(self, templates: list[MotiTemplateInfo]) -> None:
        self._templates = templates
        saved_path = self._profile.selected_template_path
        self.template_combo.blockSignals(True)
        try:
            self.template_combo.clear()
            self.template_combo.addItem("기본 Basic Title (내장 폴백)", "")
            selected_idx = 0
            for idx, tpl in enumerate(templates, start=1):
                label = f"{tpl.category} / {tpl.name}"
                self.template_combo.addItem(label, tpl.path)
                if saved_path and tpl.path == saved_path:
                    selected_idx = idx
            self.template_combo.setCurrentIndex(selected_idx)
        finally:
            self.template_combo.blockSignals(False)
        self.refresh_tpl_btn.setEnabled(True)
        self._refresh_info_tooltip()

    def open_tools_dialog(self) -> None:
        dialog = ToolsDialog(self._profile, parent=self)
        if dialog.exec():
            self._profile = dialog.get_profile()
            self._settings_store.save_profile(self._profile)
            self._refresh_info_tooltip()
            self.status_label.setText(
                f"고급 도구 저장됨 ({MODE_KO_LABELS.get(self._profile.split_mode, '')}, "
                f"최대 {self._profile.max_chars_per_line}자)"
            )

    def open_settings_dialog(self) -> None:
        dialog = SettingsDialog(
            self._profile,
            self._glossary,
            settings_store=self._settings_store,
            secret_store=self._secret_store,
            parent=self,
        )
        if dialog.exec():
            self._profile = dialog.get_profile()
            self._glossary = dialog.get_glossary()
            self._settings_store.save_profile(self._profile)
            self._settings_store.save_glossary(self._glossary)
            self._refresh_info_tooltip()
            self.status_label.setText("설정이 저장되었습니다.")

    def start_generation(self) -> None:
        if self._selected_file is None:
            return
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            return

        self.result_group.setVisible(False)
        self.progress_bar.setValue(0)
        self.generate_btn.setEnabled(False)
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.settings_btn.setEnabled(False)
        self.tools_btn.setEnabled(False)
        self._start_time = time.monotonic()
        self._elapsed_timer.start()

        self._pipeline_worker = PipelineWorker(
            input_path=self._selected_file,
            profile=self._profile,
            glossary=self._glossary,
            raw_only=self.raw_only_check.isChecked(),
            settings_store=self._settings_store,
            secret_store=self._secret_store,
            parent=self,
        )
        self._pipeline_worker.progress.connect(self._on_progress)
        self._pipeline_worker.finished_result.connect(self._on_finished)
        self._pipeline_worker.failed.connect(self._on_failed)
        self._pipeline_worker.cancelled.connect(self._on_cancelled)
        self._pipeline_worker.start()

    def cancel_generation(self) -> None:
        if self._pipeline_worker and self._pipeline_worker.isRunning():
            self._pipeline_worker.cancel()
            self.cancel_btn.setEnabled(False)
            self.status_label.setText("취소 요청 중...")

    def _update_elapsed_label(self) -> None:
        elapsed = int(time.monotonic() - self._start_time)
        self.elapsed_label.setText(f"경과: {elapsed}초")

    def _restore_controls(self) -> None:
        self._elapsed_timer.stop()
        self.generate_btn.setEnabled(self._selected_file is not None)
        self.cancel_btn.setVisible(False)
        self.settings_btn.setEnabled(True)
        self.tools_btn.setEnabled(True)

    def _on_progress(self, pct: int, message: str) -> None:
        self.progress_bar.setValue(pct)
        self.status_label.setText(message)

    def _apply_result_to_ui(self, result: PipelineResult) -> None:
        self._last_result = result
        self._has_unsaved_edits = False
        self.save_edits_btn.setEnabled(False)
        self.subtitle_table.set_segments(
            result.segments,
            max_chars_per_line=self._profile.max_chars_per_line,
            count_spaces=self._profile.count_spaces,
        )
        self.open_srt_btn.setEnabled(bool(result.srt_path and result.srt_path.is_file()))
        self.open_txt_btn.setEnabled(bool(result.txt_path and result.txt_path.is_file()))
        self.open_fcpxml_btn.setEnabled(bool(result.fcpxml_path and result.fcpxml_path.is_file()))
        self.open_fcp_btn.setEnabled(bool(result.fcpxml_path and result.fcpxml_path.is_file()))
        self.result_group.setVisible(True)
        QTimer.singleShot(0, lambda: self.scroll_area.ensureWidgetVisible(self.open_fcp_btn, 0, 24))

    def _on_finished(self, result: PipelineResult) -> None:
        self._restore_controls()
        self._apply_result_to_ui(result)
        self.progress_bar.setValue(100)
        cache_tag = " (캐시 사용)" if result.from_cache else ""
        self.status_label.setText(f"완료! 총 {len(result.segments)}개 자막 생성{cache_tag}")

        if result.warnings:
            QMessageBox.information(
                self,
                "참고 안내",
                "자막 생성은 완료되었지만 다음 안내 사항이 있습니다:\n\n"
                + "\n".join(f"• {w}" for w in result.warnings[:6]),
            )

    def _on_table_edited(self, _segments: list) -> None:
        self._has_unsaved_edits = True
        self.save_edits_btn.setEnabled(True)
        self.status_label.setText("편집된 내용이 있습니다. [편집 내용 저장]을 눌러 반영하세요.")

    def _result_output_target(self) -> tuple[Path, str] | None:
        if self._last_result is None:
            return None
        base_file = self._last_result.srt_path or self._last_result.fcpxml_path
        if base_file is not None:
            return base_file.parent, base_file.stem
        if self._selected_file is not None:
            return self._selected_file.parent, self._selected_file.stem
        return None

    def reapply_rules_and_template(self) -> None:
        """API 재호출 없이 현재 자막 규칙·분할 모드·FCP 타이틀 템플릿으로 결과를 즉시 재생성한다."""
        if self._last_result is None:
            return
        target = self._result_output_target()
        if target is None:
            return
        out_dir, stem = target
        base_segs = self._last_result.corrected_segments or self._last_result.raw_segments
        updated = reexport_from_segments(
            base_segs,
            self._profile,
            output_dir=out_dir,
            project_name=stem,
            apply_split=True,
            raw_segments=self._last_result.raw_segments,
            raw_srt_path=self._last_result.raw_srt_path,
            detected_fps=self._last_result.detected_fps,
        )
        self._apply_result_to_ui(updated)
        self.status_label.setText(
            f"규칙·템플릿 재적용 완료 ({len(updated.segments)}개 자막, API 미호출)"
        )

    def save_table_edits(self) -> None:
        """비교 테이블에서 직접 편집한 텍스트로 `.srt`/`.txt`/`.fcpxml`을 덮어쓰기 저장한다."""
        if self._last_result is None:
            return
        target = self._result_output_target()
        if target is None:
            return
        out_dir, stem = target
        edited_segs = self.subtitle_table.get_segments()
        updated = reexport_from_segments(
            edited_segs,
            self._profile,
            output_dir=out_dir,
            project_name=stem,
            apply_split=False,
            raw_segments=self._last_result.raw_segments,
            raw_srt_path=self._last_result.raw_srt_path,
            detected_fps=self._last_result.detected_fps,
        )
        # 이후 규칙 재적용 시에도 직접 편집한 내용을 베이스로 보존
        updated = updated.model_copy(update={"corrected_segments": edited_segs})
        self._apply_result_to_ui(updated)
        self.status_label.setText(f"편집 내용 저장 완료 ({len(updated.segments)}개 자막)")

    def _on_failed(self, error_msg: str) -> None:
        self._restore_controls()
        self.status_label.setText("오류 발생")
        QMessageBox.critical(self, "자막 생성 실패", error_msg)

    def _on_cancelled(self) -> None:
        self._restore_controls()
        self.progress_bar.setValue(0)
        self.status_label.setText("작업이 취소되었습니다.")

    def _reveal_result_file(self, kind: str) -> None:
        if self._last_result is None:
            return
        target: Path | None = None
        if kind == "srt":
            target = self._last_result.srt_path
        elif kind == "txt":
            target = self._last_result.txt_path
        elif kind == "fcpxml":
            target = self._last_result.fcpxml_path
        elif kind == "folder":
            target = self._last_result.srt_path or self._last_result.fcpxml_path

        if target and target.exists():
            subprocess.run(["open", "-R", str(target)], check=False)

    def _open_result_in_fcp(self) -> None:
        if self._last_result and self._last_result.fcpxml_path:
            ok = open_in_final_cut_pro(self._last_result.fcpxml_path)
            if not ok:
                QMessageBox.information(
                    self,
                    "Final Cut Pro 열기 안내",
                    "Final Cut Pro를 자동으로 실행하지 못해 Finder에서 .fcpxml 위치를 표시했습니다.",
                )
