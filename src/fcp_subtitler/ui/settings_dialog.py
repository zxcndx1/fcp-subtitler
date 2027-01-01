"""설정 다이얼로그 (AI 교정 / 용어집 / API & 시스템 3탭)."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fcp_subtitler.core.audio import find_ffmpeg
from fcp_subtitler.core.models import GlossaryEntry, SubtitleProfile
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.core.stt_tinyasr import find_tinyasr_library, is_tinyasr_model_ready
from fcp_subtitler.ui.theme import wrap_with_apple_stepper
from fcp_subtitler.ui.worker import ApiTestWorker, ModelListWorker, TinyAsrDownloadWorker

GROQ_MODEL_PRESETS = ["whisper-large-v3-turbo", "whisper-large-v3"]
GEMINI_MODEL_PRESETS = ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-pro"]


class SettingsDialog(QDialog):
    """AI 교정, 사용자 용어집, API 키(Keychain) 및 시스템 설정 다이얼로그."""

    def __init__(
        self,
        profile: SubtitleProfile,
        glossary: list[GlossaryEntry],
        settings_store: SettingsStore,
        secret_store: SecretStore,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("설정")
        self.setMinimumSize(560, 480)
        self._base_profile = profile.model_copy(deep=True)
        self._settings_store = settings_store
        self._secret_store = secret_store
        self._api_worker: ApiTestWorker | None = None
        self._model_worker: ModelListWorker | None = None
        self._tinyasr_worker: TinyAsrDownloadWorker | None = None

        self._build_ui()
        self._load_values(profile, glossary)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_ai_tab(), "AI 교정")
        self.tabs.addTab(self._build_glossary_tab(), "용어집")
        self.tabs.addTab(self._build_api_tab(), "API && 시스템")
        root.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_btn.setText("저장")
        save_btn.setProperty("variant", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _build_ai_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        ai_group = QGroupBox("Gemini 교정 규칙")
        form = QFormLayout(ai_group)

        self.remove_fillers_check = QCheckBox("추임새 자동 제거 (기본값)")
        form.addRow("", self.remove_fillers_check)

        self.filler_words_input = QLineEdit()
        self.filler_words_input.setPlaceholderText("쉼표로 구분 (예: 음, 어, 그, 아, 이제)")
        self.remove_fillers_check.toggled.connect(self.filler_words_input.setEnabled)
        form.addRow("추임새 단어:", self.filler_words_input)

        self.proofread_level_combo = QComboBox()
        self.proofread_level_combo.addItem("최소 (오탈자·띄어쓰기만)", "minimal")
        self.proofread_level_combo.addItem("표준 (오탈자 + 고유명사 + 자연 정리)", "standard")
        self.proofread_level_combo.addItem("윤문 (간결한 영상 자막체)", "polish")
        form.addRow("교정 강도:", self.proofread_level_combo)

        self.custom_instruction_edit = QPlainTextEdit()
        self.custom_instruction_edit.setPlaceholderText(
            "예: IT 리뷰 영상입니다. 해요체를 유지하고 영문 약어는 대문자로 표기하세요."
        )
        self.custom_instruction_edit.setMaximumHeight(90)
        form.addRow("추가 지시문:", self.custom_instruction_edit)
        layout.addWidget(ai_group)

        sync_group = QGroupBox("싱크 미세 설정 및 출력 파일")
        sync_form = QFormLayout(sync_group)

        self.min_duration_spin = QSpinBox()
        self.min_duration_spin.setRange(200, 5000)
        self.min_duration_spin.setSingleStep(50)
        self.min_duration_spin.setSuffix(" ms")
        sync_form.addRow(
            "최소 노출 시간:",
            wrap_with_apple_stepper(self.min_duration_spin, min_input_width=96),
        )

        self.min_gap_spin = QSpinBox()
        self.min_gap_spin.setRange(0, 1000)
        self.min_gap_spin.setSingleStep(10)
        self.min_gap_spin.setSuffix(" ms")
        sync_form.addRow(
            "자막 간 최소 간격:",
            wrap_with_apple_stepper(self.min_gap_spin, min_input_width=96),
        )

        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(-10000, 10000)
        self.offset_spin.setSingleStep(50)
        self.offset_spin.setSuffix(" ms")
        sync_form.addRow(
            "전체 싱크 오프셋:",
            wrap_with_apple_stepper(self.offset_spin, min_input_width=96),
        )

        out_row = QHBoxLayout()
        self.save_raw_srt_check = QCheckBox(".raw.srt 백업")
        self.save_txt_check = QCheckBox(".txt 대본 저장")
        self.save_fcpxml_check = QCheckBox(".fcpxml 생성")
        out_row.addWidget(self.save_raw_srt_check)
        out_row.addWidget(self.save_txt_check)
        out_row.addWidget(self.save_fcpxml_check)
        sync_form.addRow("출력 옵션:", out_row)

        layout.addWidget(sync_group)
        layout.addStretch(1)
        return tab

    def _build_glossary_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        hint = QLabel("Gemini 교정 시 우선 적용할 고유명사·브랜드명·전문용어를 등록하세요.")
        hint.setObjectName("MutedLabel")
        layout.addWidget(hint)

        self.glossary_table = QTableWidget(0, 3)
        self.glossary_table.setHorizontalHeaderLabels(["오인식 단어", "표준 표기", "메모"])
        self.glossary_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.glossary_table, 1)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("행 추가")
        add_btn.clicked.connect(lambda: self._append_glossary_row("", "", ""))
        del_btn = QPushButton("선택 삭제")
        del_btn.clicked.connect(self._remove_selected_glossary_rows)
        import_btn = QPushButton("JSON 가져오기")
        import_btn.clicked.connect(self._import_glossary)
        export_btn = QPushButton("JSON 내보내기")
        export_btn.clicked.connect(self._export_glossary)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(import_btn)
        btn_row.addWidget(export_btn)
        layout.addLayout(btn_row)
        return tab

    def _build_api_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        api_group = QGroupBox("API 키 (macOS Keychain에 암호화 저장)")
        api_form = QFormLayout(api_group)

        groq_row = QHBoxLayout()
        self.groq_key_input = QLineEdit()
        self.groq_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.groq_key_input.setPlaceholderText("gsk_...")
        self.groq_test_btn = QPushButton("연결 테스트")
        self.groq_test_btn.clicked.connect(lambda: self._run_api_test("groq"))
        self.groq_fetch_btn = QPushButton("모델 불러오기")
        self.groq_fetch_btn.clicked.connect(lambda: self._run_model_fetch("groq"))
        groq_row.addWidget(self.groq_key_input, 1)
        groq_row.addWidget(self.groq_test_btn)
        groq_row.addWidget(self.groq_fetch_btn)
        api_form.addRow("GROQ_API_KEY:", groq_row)

        gemini_row = QHBoxLayout()
        self.gemini_key_input = QLineEdit()
        self.gemini_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.gemini_key_input.setPlaceholderText("AIza...")
        self.gemini_test_btn = QPushButton("연결 테스트")
        self.gemini_test_btn.clicked.connect(lambda: self._run_api_test("gemini"))
        self.gemini_fetch_btn = QPushButton("모델 불러오기")
        self.gemini_fetch_btn.clicked.connect(lambda: self._run_model_fetch("gemini"))
        gemini_row.addWidget(self.gemini_key_input, 1)
        gemini_row.addWidget(self.gemini_test_btn)
        gemini_row.addWidget(self.gemini_fetch_btn)
        api_form.addRow("GEMINI_API_KEY:", gemini_row)

        self.api_status_label = QLabel("")
        self.api_status_label.setWordWrap(True)
        api_form.addRow("", self.api_status_label)

        self.groq_model_combo = QComboBox()
        self.groq_model_combo.setEditable(True)
        self.groq_model_combo.addItems(GROQ_MODEL_PRESETS)
        api_form.addRow("Groq STT 모델:", self.groq_model_combo)

        self.gemini_model_combo = QComboBox()
        self.gemini_model_combo.setEditable(True)
        self.gemini_model_combo.addItems(GEMINI_MODEL_PRESETS)
        api_form.addRow("Gemini 모델:", self.gemini_model_combo)

        self.gemini_timeout_spin = QSpinBox()
        self.gemini_timeout_spin.setRange(10, 180)
        self.gemini_timeout_spin.setSingleStep(5)
        self.gemini_timeout_spin.setSuffix(" 초")
        self.gemini_timeout_spin.setToolTip(
            "응답 지연이나 서버 혼잡(503) 시 지정 시간 후 재시도 없이 원본 자막으로 빠르게 폴백합니다."
        )
        api_form.addRow(
            "Gemini 타임아웃:",
            wrap_with_apple_stepper(self.gemini_timeout_spin, min_input_width=96),
        )

        layout.addWidget(api_group)

        sys_group = QGroupBox("FFmpeg 및 로컬 STT 캐시")
        sys_form = QFormLayout(sys_group)

        ff_row = QHBoxLayout()
        self.ffmpeg_path_input = QLineEdit()
        self.ffmpeg_path_input.setPlaceholderText("비워두면 자동 탐색 (/usr/local/bin/ffmpeg 등)")
        ff_browse = QPushButton("찾아보기...")
        ff_browse.clicked.connect(self._browse_ffmpeg)
        ff_row.addWidget(self.ffmpeg_path_input, 1)
        ff_row.addWidget(ff_browse)
        sys_form.addRow("ffmpeg 경로:", ff_row)

        self.ffmpeg_status_label = QLabel("")
        self.ffmpeg_path_input.textChanged.connect(self._update_ffmpeg_status)
        sys_form.addRow("상태:", self.ffmpeg_status_label)

        cache_row = QHBoxLayout()
        self.use_cache_check = QCheckBox("로컬 STT 캐시 사용 (재교정 시 Groq 할당량 절약)")
        clear_cache_btn = QPushButton("캐시 비우기")
        clear_cache_btn.clicked.connect(self._clear_cache)
        cache_row.addWidget(self.use_cache_check, 1)
        cache_row.addWidget(clear_cache_btn)
        sys_form.addRow("", cache_row)

        tiny_row = QHBoxLayout()
        self.tinyasr_status_label = QLabel("")
        self.tinyasr_dl_btn = QPushButton("한국어 모델 다운로드")
        self.tinyasr_dl_btn.clicked.connect(self._download_tinyasr_ko)
        tiny_row.addWidget(self.tinyasr_status_label, 1)
        tiny_row.addWidget(self.tinyasr_dl_btn)
        sys_form.addRow("TinyASR 오프라인:", tiny_row)

        self.tinyasr_threads_spin = QSpinBox()
        self.tinyasr_threads_spin.setRange(1, 8)
        self.tinyasr_threads_spin.setSingleStep(1)
        self.tinyasr_threads_spin.setSuffix(" 스레드")
        sys_form.addRow(
            "TinyASR CPU:",
            wrap_with_apple_stepper(self.tinyasr_threads_spin, min_input_width=96),
        )

        layout.addWidget(sys_group)
        layout.addStretch(1)
        return tab

    def _load_values(self, profile: SubtitleProfile, glossary: list[GlossaryEntry]) -> None:
        self.remove_fillers_check.setChecked(profile.remove_fillers)
        self.filler_words_input.setText(", ".join(profile.filler_words))
        self.filler_words_input.setEnabled(profile.remove_fillers)

        level_idx = self.proofread_level_combo.findData(profile.proofread_level)
        self.proofread_level_combo.setCurrentIndex(max(0, level_idx))
        self.custom_instruction_edit.setPlainText(profile.custom_instruction)

        self.min_duration_spin.setValue(profile.min_duration_ms)
        self.min_gap_spin.setValue(profile.min_gap_ms)
        self.offset_spin.setValue(profile.global_offset_ms)
        self.save_raw_srt_check.setChecked(profile.save_raw_srt)
        self.save_txt_check.setChecked(profile.save_txt)
        self.save_fcpxml_check.setChecked(profile.save_fcpxml)

        for entry in glossary:
            self._append_glossary_row(entry.source, entry.target, entry.note)

        self.groq_key_input.setText(self._secret_store.get_groq_api_key())
        self.gemini_key_input.setText(self._secret_store.get_gemini_api_key())
        self.groq_model_combo.setCurrentText(profile.groq_model)
        self.gemini_model_combo.setCurrentText(profile.gemini_model)
        self.gemini_timeout_spin.setValue(profile.gemini_timeout_sec)

        self.ffmpeg_path_input.setText(profile.ffmpeg_path)
        self._update_ffmpeg_status(profile.ffmpeg_path)
        self.use_cache_check.setChecked(profile.use_cache)
        self.tinyasr_threads_spin.setValue(profile.tinyasr_threads)
        self._update_tinyasr_status()

    def _append_glossary_row(self, source: str, target: str, note: str) -> None:
        row = self.glossary_table.rowCount()
        self.glossary_table.insertRow(row)
        self.glossary_table.setItem(row, 0, QTableWidgetItem(source))
        self.glossary_table.setItem(row, 1, QTableWidgetItem(target))
        self.glossary_table.setItem(row, 2, QTableWidgetItem(note))

    def _remove_selected_glossary_rows(self) -> None:
        selected = sorted({idx.row() for idx in self.glossary_table.selectedIndexes()}, reverse=True)
        for row in selected:
            self.glossary_table.removeRow(row)

    def _import_glossary(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "용어집 JSON 가져오기", "", "JSON Files (*.json)"
        )
        if not path_str:
            return
        try:
            data = json.loads(Path(path_str).read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("배열(list) 형식의 JSON이어야 합니다.")
            self.glossary_table.setRowCount(0)
            for item in data:
                entry = GlossaryEntry.model_validate(item)
                self._append_glossary_row(entry.source, entry.target, entry.note)
        except Exception as exc:
            QMessageBox.warning(self, "가져오기 실패", f"용어집을 불러오지 못했습니다:\n{exc}")

    def _export_glossary(self) -> None:
        path_str, _ = QFileDialog.getSaveFileName(
            self, "용어집 JSON 내보내기", "glossary.json", "JSON Files (*.json)"
        )
        if not path_str:
            return
        try:
            payload = [entry.model_dump(mode="json") for entry in self.get_glossary()]
            Path(path_str).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception as exc:
            QMessageBox.warning(self, "내보내기 실패", f"용어집 저장에 실패했습니다:\n{exc}")

    def _browse_ffmpeg(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "ffmpeg 실행 파일 선택")
        if path_str:
            self.ffmpeg_path_input.setText(path_str)

    def _update_ffmpeg_status(self, path_text: str) -> None:
        detected = find_ffmpeg(path_text.strip())
        if detected:
            self.ffmpeg_status_label.setText(f"✅ 감지됨: {detected}")
        else:
            self.ffmpeg_status_label.setText("⚠️ 미설치 또는 경로 확인 필요")

    def _clear_cache(self) -> None:
        removed = self._settings_store.clear_cache()
        QMessageBox.information(self, "캐시 비우기", f"로컬 STT 캐시 파일 {removed}개를 삭제했습니다.")

    def _update_tinyasr_status(self) -> None:
        if find_tinyasr_library() is None:
            self.tinyasr_status_label.setText("⚠️ 네이티브 라이브러리 없음")
            self.tinyasr_dl_btn.setEnabled(False)
            return
        if is_tinyasr_model_ready(self._settings_store.paths.tinyasr_models_dir, "ko"):
            self.tinyasr_status_label.setText("✅ 한국어 모델 준비됨 (오프라인 사용 가능)")
            self.tinyasr_dl_btn.setText("다시 확인")
        else:
            self.tinyasr_status_label.setText("⬇️ 미설치 (실행 시 자동 다운로드 ~37MB)")
            self.tinyasr_dl_btn.setText("한국어 모델 다운로드")
        self.tinyasr_dl_btn.setEnabled(True)

    def _download_tinyasr_ko(self) -> None:
        if self._tinyasr_worker and self._tinyasr_worker.isRunning():
            return
        self.tinyasr_dl_btn.setEnabled(False)
        self.tinyasr_status_label.setText("⏳ TinyASR 한국어 모델 다운로드 시작...")
        self._tinyasr_worker = TinyAsrDownloadWorker(
            models_dir=self._settings_store.paths.tinyasr_models_dir,
            language="ko",
            parent=self,
        )
        self._tinyasr_worker.progress.connect(
            lambda _pct, msg: self.tinyasr_status_label.setText(f"⏳ {msg}")
        )
        self._tinyasr_worker.finished_download.connect(self._on_tinyasr_download_done)
        self._tinyasr_worker.start()

    def _on_tinyasr_download_done(self, ok: bool, message: str) -> None:
        if ok:
            self._update_tinyasr_status()
        else:
            self.tinyasr_status_label.setText(f"❌ {message}")
            self.tinyasr_dl_btn.setEnabled(True)

    def _set_api_buttons_enabled(self, enabled: bool) -> None:
        self.groq_test_btn.setEnabled(enabled)
        self.gemini_test_btn.setEnabled(enabled)
        self.groq_fetch_btn.setEnabled(enabled)
        self.gemini_fetch_btn.setEnabled(enabled)

    def _run_api_test(self, provider: str) -> None:
        if (self._api_worker and self._api_worker.isRunning()) or (
            self._model_worker and self._model_worker.isRunning()
        ):
            return
        key = (
            self.groq_key_input.text().strip()
            if provider == "groq"
            else self.gemini_key_input.text().strip()
        )
        model = self.gemini_model_combo.currentText().strip() if provider == "gemini" else ""
        self.api_status_label.setText(f"⏳ {provider.upper()} API 연결 확인 중...")
        self._set_api_buttons_enabled(False)

        self._api_worker = ApiTestWorker(provider=provider, api_key=key, model=model, parent=self)
        self._api_worker.finished_test.connect(self._on_api_test_done)
        self._api_worker.start()

    def _on_api_test_done(self, provider: str, ok: bool, message: str) -> None:
        prefix = "✅" if ok else "❌"
        self.api_status_label.setText(f"{prefix} [{provider.upper()}] {message}")
        self._set_api_buttons_enabled(True)

    def _run_model_fetch(self, provider: str) -> None:
        if (self._api_worker and self._api_worker.isRunning()) or (
            self._model_worker and self._model_worker.isRunning()
        ):
            return
        key = (
            self.groq_key_input.text().strip()
            if provider == "groq"
            else self.gemini_key_input.text().strip()
        )
        self.api_status_label.setText(f"⏳ {provider.upper()} 사용 가능 모델 목록 조회 중...")
        self._set_api_buttons_enabled(False)

        self._model_worker = ModelListWorker(provider=provider, api_key=key, parent=self)
        self._model_worker.finished_models.connect(self._on_model_list_loaded)
        self._model_worker.start()

    def _on_model_list_loaded(
        self,
        provider: str,
        ok: bool,
        models: list[str],
        message: str,
    ) -> None:
        if ok and models:
            combo = self.groq_model_combo if provider == "groq" else self.gemini_model_combo
            current = combo.currentText().strip()
            combo.blockSignals(True)
            try:
                combo.clear()
                combo.addItems(models)
                if current:
                    combo.setCurrentText(current)
                else:
                    combo.setCurrentIndex(0)
            finally:
                combo.blockSignals(False)
        prefix = "✅" if ok else "❌"
        self.api_status_label.setText(f"{prefix} [{provider.upper()}] {message}")
        self._set_api_buttons_enabled(True)

    def _on_save(self) -> None:
        groq_key = self.groq_key_input.text().strip()
        gemini_key = self.gemini_key_input.text().strip()
        if groq_key:
            self._secret_store.set_groq_api_key(groq_key)
        if gemini_key:
            self._secret_store.set_gemini_api_key(gemini_key)
        self.accept()

    def get_profile(self) -> SubtitleProfile:
        """현재 UI 상태를 반영한 `SubtitleProfile`을 반환한다."""
        fillers = [w.strip() for w in self.filler_words_input.text().split(",") if w.strip()]
        return self._base_profile.model_copy(
            update={
                "remove_fillers": self.remove_fillers_check.isChecked(),
                "filler_words": fillers,
                "proofread_level": str(self.proofread_level_combo.currentData() or "standard"),
                "custom_instruction": self.custom_instruction_edit.toPlainText().strip(),
                "min_duration_ms": self.min_duration_spin.value(),
                "min_gap_ms": self.min_gap_spin.value(),
                "global_offset_ms": self.offset_spin.value(),
                "save_raw_srt": self.save_raw_srt_check.isChecked(),
                "save_txt": self.save_txt_check.isChecked(),
                "save_fcpxml": self.save_fcpxml_check.isChecked(),
                "groq_model": self.groq_model_combo.currentText().strip() or "whisper-large-v3-turbo",
                "gemini_model": self.gemini_model_combo.currentText().strip() or "gemini-3.8-flash",
                "gemini_timeout_sec": self.gemini_timeout_spin.value(),
                "tinyasr_threads": self.tinyasr_threads_spin.value(),
                "ffmpeg_path": self.ffmpeg_path_input.text().strip(),
                "use_cache": self.use_cache_check.isChecked(),
            }
        )

    def get_glossary(self) -> list[GlossaryEntry]:
        """테이블에 입력된 용어집 목록을 반환한다."""
        entries: list[GlossaryEntry] = []
        for row in range(self.glossary_table.rowCount()):
            src_item = self.glossary_table.item(row, 0)
            tgt_item = self.glossary_table.item(row, 1)
            note_item = self.glossary_table.item(row, 2)
            target = (tgt_item.text() if tgt_item else "").strip()
            if not target:
                continue
            entries.append(
                GlossaryEntry(
                    source=(src_item.text() if src_item else "").strip(),
                    target=target,
                    note=(note_item.text() if note_item else "").strip(),
                )
            )
        return entries
