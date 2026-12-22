"""고급 도구 다이얼로그 (문자 일괄 지우기, 4모드 자막 분할, 스마트 프리셋, 슬라이더)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from fcp_subtitler.core.caption_splitter import (
    CUSTOM_PRESET_NAME,
    SMART_PRESETS,
    apply_preset_to_profile,
)
from fcp_subtitler.core.models import SubtitleProfile
from fcp_subtitler.ui.theme import wrap_with_apple_stepper

DEFAULT_SYMBOLS = ', . - "'

SPLIT_MODE_LABELS: list[tuple[str, str]] = [
    ("standard", "표준"),
    ("word", "단어별"),
    ("smart", "스마트"),
    ("timeline", "타임라인"),
]


class ToolsDialog(QDialog):
    """문자 일괄 지우기 및 자막 분할 콘트롤 다이얼로그."""

    def __init__(self, profile: SubtitleProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("고급 도구 — 자막 콘트롤")
        self.setMinimumWidth(460)
        self._base_profile = profile.model_copy(deep=True)
        self._updating_preset = False
        self._build_ui()
        self._load_values(self._base_profile)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        # 1. 문자 일괄 지우기 그룹
        symbol_group = QGroupBox("문자 일괄 지우기")
        sym_layout = QVBoxLayout(symbol_group)
        self.remove_symbols_check = QCheckBox("지정한 기호를 자막에서 일괄 제거")
        sym_layout.addWidget(self.remove_symbols_check)

        sym_row = QHBoxLayout()
        self.symbols_input = QLineEdit()
        self.symbols_input.setPlaceholderText('공백으로 구분 (예: , . - ")')
        self.reset_symbols_btn = QPushButton("초기화")
        self.reset_symbols_btn.clicked.connect(lambda: self.symbols_input.setText(DEFAULT_SYMBOLS))
        sym_row.addWidget(self.symbols_input, 1)
        sym_row.addWidget(self.reset_symbols_btn)
        sym_layout.addLayout(sym_row)
        self.remove_symbols_check.toggled.connect(self.symbols_input.setEnabled)
        self.remove_symbols_check.toggled.connect(self.reset_symbols_btn.setEnabled)
        root.addWidget(symbol_group)

        # 2. 자막 분할 모드 선택
        mode_group = QGroupBox("자막 콘트롤 모드")
        mode_layout = QVBoxLayout(mode_group)
        btn_row = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        for idx, (mode_key, label) in enumerate(SPLIT_MODE_LABELS):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumHeight(32)
            btn.setProperty("variant", "segment")
            self.mode_group.addButton(btn, idx)
            self.mode_buttons[mode_key] = btn
            btn_row.addWidget(btn)
        self.mode_group.idToggled.connect(self._on_mode_changed)
        mode_layout.addLayout(btn_row)

        self.mode_desc_label = QLabel("")
        self.mode_desc_label.setWordWrap(True)
        self.mode_desc_label.setObjectName("MutedLabel")
        mode_layout.addWidget(self.mode_desc_label)
        root.addWidget(mode_group)

        # 3. 스마트 상세 설정
        self.smart_group = QGroupBox("스마트 분할 설정")
        smart_form = QFormLayout(self.smart_group)

        self.preset_combo = QComboBox()
        for name in SMART_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.addItem(CUSTOM_PRESET_NAME)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        smart_form.addRow("프리셋:", self.preset_combo)

        self.max_chars_slider, self.max_chars_spin = self._make_slider_pair(8, 45, 20)
        smart_form.addRow("한 줄 최대 글자 수:", self._wrap_pair(self.max_chars_slider, self.max_chars_spin))

        self.min_chars_slider, self.min_chars_spin = self._make_slider_pair(1, 15, 2)
        smart_form.addRow("최소 글자 수:", self._wrap_pair(self.min_chars_slider, self.min_chars_spin))

        self.max_lines_combo = QComboBox()
        self.max_lines_combo.addItem("1줄 (쇼츠/릴스)", 1)
        self.max_lines_combo.addItem("2줄 (일반/유튜브)", 2)
        self.max_lines_combo.currentIndexChanged.connect(self._mark_custom_preset)
        smart_form.addRow("최대 줄 수:", self.max_lines_combo)

        self.count_spaces_check = QCheckBox("글자 수 계산 시 공백 포함")
        self.count_spaces_check.toggled.connect(self._mark_custom_preset)
        smart_form.addRow("", self.count_spaces_check)

        self.max_duration_spin = QDoubleSpinBox()
        self.max_duration_spin.setRange(1.5, 12.0)
        self.max_duration_spin.setSingleStep(0.5)
        self.max_duration_spin.setSuffix(" 초")
        self.max_duration_spin.valueChanged.connect(self._mark_custom_preset)
        smart_form.addRow(
            "최대 노출 시간:",
            wrap_with_apple_stepper(self.max_duration_spin, min_input_width=90),
        )

        self.split_flex_slider, self.split_flex_spin = self._make_slider_pair(0, 15, 5)
        smart_form.addRow("분할 유연성:", self._wrap_pair(self.split_flex_slider, self.split_flex_spin))

        root.addWidget(self.smart_group)

        # 4. 타임라인 고정 간격 설정
        self.timeline_group = QGroupBox("타임라인 분할 설정")
        tl_form = QFormLayout(self.timeline_group)
        self.timeline_interval_spin = QDoubleSpinBox()
        self.timeline_interval_spin.setRange(0.5, 10.0)
        self.timeline_interval_spin.setSingleStep(0.5)
        self.timeline_interval_spin.setSuffix(" 초")
        tl_form.addRow(
            "고정 간격:",
            wrap_with_apple_stepper(self.timeline_interval_spin, min_input_width=90),
        )
        root.addWidget(self.timeline_group)

        # 하단 확인/취소
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        save_btn = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_btn.setText("적용")
        save_btn.setProperty("variant", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _make_slider_pair(self, low: int, high: int, initial: int) -> tuple[QSlider, QSpinBox]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setValue(initial)
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(initial)
        slider.valueChanged.connect(spin.setValue)
        spin.valueChanged.connect(slider.setValue)
        spin.valueChanged.connect(self._mark_custom_preset)
        return slider, spin

    @staticmethod
    def _wrap_pair(slider: QSlider, spin: QSpinBox) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        spin.setFixedWidth(56)
        layout.addWidget(slider, 1)
        layout.addWidget(wrap_with_apple_stepper(spin, min_input_width=56))
        return container

    def _load_values(self, p: SubtitleProfile) -> None:
        self._updating_preset = True
        try:
            self.remove_symbols_check.setChecked(p.remove_symbols)
            self.symbols_input.setText(p.symbols_to_remove)
            self.symbols_input.setEnabled(p.remove_symbols)
            self.reset_symbols_btn.setEnabled(p.remove_symbols)

            target_btn = self.mode_buttons.get(p.split_mode, self.mode_buttons["smart"])
            target_btn.setChecked(True)

            if p.preset_name in SMART_PRESETS:
                self.preset_combo.setCurrentText(p.preset_name)
            else:
                self.preset_combo.setCurrentText(CUSTOM_PRESET_NAME)

            self.max_chars_spin.setValue(p.max_chars_per_line)
            self.min_chars_spin.setValue(p.min_chars_per_line)
            line_idx = 0 if p.max_lines == 1 else 1
            self.max_lines_combo.setCurrentIndex(line_idx)
            self.count_spaces_check.setChecked(p.count_spaces)
            self.max_duration_spin.setValue(p.max_duration_ms / 1000.0)
            self.split_flex_spin.setValue(p.split_flex)
            self.timeline_interval_spin.setValue(p.timeline_interval_ms / 1000.0)
        finally:
            self._updating_preset = False
        self._refresh_mode_visibility()

    def _selected_mode(self) -> str:
        for mode_key, btn in self.mode_buttons.items():
            if btn.isChecked():
                return mode_key
        return "smart"

    def _on_mode_changed(self, _id: int, checked: bool) -> None:
        if checked:
            self._refresh_mode_visibility()

    def _refresh_mode_visibility(self) -> None:
        mode = self._selected_mode()
        self.smart_group.setVisible(mode in {"smart", "standard"})
        self.timeline_group.setVisible(mode == "timeline")
        desc_map = {
            "standard": "Whisper/Gemini 문장 단위를 유지하고 줄바꿈만 적용합니다.",
            "word": "단어 단위로 빠르게 자막을 분할합니다. 쇼츠·릴스에 적합합니다.",
            "smart": "한국어 종결·연결어미와 조사 보호 규칙으로 자연스러운 의미 단위 분할을 수행합니다.",
            "timeline": "설정한 고정 시간 간격으로 자막을 균일하게 나눕니다.",
        }
        self.mode_desc_label.setText(desc_map.get(mode, ""))
        self.adjustSize()

    def _on_preset_changed(self, preset_name: str) -> None:
        if self._updating_preset or preset_name == CUSTOM_PRESET_NAME:
            return
        updated = apply_preset_to_profile(self._base_profile, preset_name)
        self._updating_preset = True
        try:
            self.max_chars_spin.setValue(updated.max_chars_per_line)
            self.min_chars_spin.setValue(updated.min_chars_per_line)
            self.max_lines_combo.setCurrentIndex(0 if updated.max_lines == 1 else 1)
            self.max_duration_spin.setValue(updated.max_duration_ms / 1000.0)
            self.split_flex_spin.setValue(updated.split_flex)
        finally:
            self._updating_preset = False

    def _mark_custom_preset(self) -> None:
        if self._updating_preset:
            return
        if self.preset_combo.currentText() != CUSTOM_PRESET_NAME:
            self._updating_preset = True
            try:
                self.preset_combo.setCurrentText(CUSTOM_PRESET_NAME)
            finally:
                self._updating_preset = False

    def get_profile(self) -> SubtitleProfile:
        """현재 UI 입력 상태를 반영한 새 `SubtitleProfile`을 반환한다."""
        max_lines_val = 1 if self.max_lines_combo.currentData() == 1 else 2
        return self._base_profile.model_copy(
            update={
                "preset_name": self.preset_combo.currentText(),
                "remove_symbols": self.remove_symbols_check.isChecked(),
                "symbols_to_remove": self.symbols_input.text().strip(),
                "split_mode": self._selected_mode(),
                "max_chars_per_line": self.max_chars_spin.value(),
                "min_chars_per_line": self.min_chars_spin.value(),
                "max_lines": max_lines_val,
                "count_spaces": self.count_spaces_check.isChecked(),
                "max_duration_ms": int(round(self.max_duration_spin.value() * 1000)),
                "split_flex": self.split_flex_spin.value(),
                "timeline_interval_ms": int(round(self.timeline_interval_spin.value() * 1000)),
            }
        )
