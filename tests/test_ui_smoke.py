"""PySide6 UI 스모크 테스트 (`QT_QPA_PLATFORM=offscreen` 환경)."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from fcp_subtitler.core.models import GlossaryEntry, MotiTemplateInfo, SubtitleProfile
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.ui.main_window import MainWindow, build_status_summary_tooltip
from fcp_subtitler.ui.settings_dialog import SettingsDialog
from fcp_subtitler.ui.tools_dialog import ToolsDialog


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_build_status_summary_tooltip() -> None:
    profile = SubtitleProfile(
        fps="29.97",
        split_mode="smart",
        preset_name="숏폼 (Shorts)",
        remove_symbols=True,
        remove_fillers=False,
    )
    tip = build_status_summary_tooltip(profile, "Namsieon YT")
    assert "FPS : 29.97" in tip
    assert "문자 일괄 지우기 : O" in tip
    assert "추임새 제거 : X" in tip
    assert "스마트 (숏폼 (Shorts))" in tip
    assert "Namsieon YT" in tip


def test_tools_dialog_roundtrip_and_preset_switch() -> None:
    _get_app()
    profile = SubtitleProfile(split_mode="smart", max_chars_per_line=20)
    dialog = ToolsDialog(profile)

    dialog.preset_combo.setCurrentText("숏폼 (Shorts)")
    assert dialog.max_chars_spin.value() == 12
    assert dialog.max_lines_combo.currentData() == 1

    # 슬라이더 수동 변경 시 자동으로 '사용자 지정' 전환
    dialog.max_chars_spin.setValue(16)
    assert dialog.preset_combo.currentText() == "사용자 지정"

    dialog.remove_symbols_check.setChecked(False)
    result = dialog.get_profile()
    assert result.max_chars_per_line == 16
    assert result.remove_symbols is False
    dialog.close()


def test_settings_dialog_roundtrip(tmp_path: Path) -> None:
    _get_app()
    store = SettingsStore(base_dir=tmp_path)
    secrets = SecretStore(load_dotenv_file=False)
    profile = SubtitleProfile(remove_fillers=True, filler_words=["음", "어"])
    glossary = [GlossaryEntry(source="그록", target="Groq", note="STT")]

    dialog = SettingsDialog(profile, glossary, settings_store=store, secret_store=secrets)
    dialog.filler_words_input.setText("음, 어, 그")
    dialog.offset_spin.setValue(-150)

    updated_profile = dialog.get_profile()
    assert updated_profile.filler_words == ["음", "어", "그"]
    assert updated_profile.global_offset_ms == -150
    assert dialog.get_glossary() == glossary
    dialog.close()


def test_main_window_templates_and_file_selection(tmp_path: Path) -> None:
    _get_app()
    store = SettingsStore(base_dir=tmp_path)
    secrets = SecretStore(load_dotenv_file=False)
    win = MainWindow(settings_store=store, secret_store=secrets, auto_scan_templates=False)

    assert win.generate_btn.isEnabled() is False
    fake_mp3 = tmp_path / "demo.mp3"
    fake_mp3.write_bytes(b"ID3demo")
    win.set_selected_file(fake_mp3)
    assert win.generate_btn.isEnabled() is True

    win._on_templates_loaded(
        [
            MotiTemplateInfo(
                name="MySub",
                category="Custom",
                path=str(tmp_path / "MySub.moti"),
                fcp_uid="~/Titles.localized/Custom/MySub/MySub.moti",
            )
        ]
    )
    assert win.template_combo.count() == 2
    assert "Custom / MySub" in win.template_combo.itemText(1)
    win.close()


def test_apple_theme_tokens_and_apply() -> None:
    from fcp_subtitler.ui.theme import APPLE_TOKENS, apply_apple_theme, build_apple_stylesheet

    app = _get_app()
    qss = build_apple_stylesheet()
    assert APPLE_TOKENS["primary"] == "#0066cc"
    assert APPLE_TOKENS["canvas_parchment"] == "#f5f5f7"
    assert "#0071e3" in qss
    assert "#1d1d1f" in qss
    apply_apple_theme(app)
    assert app.styleSheet() == qss


def test_apple_stepper_hides_default_arrows_and_steps() -> None:
    from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QPushButton

    from fcp_subtitler.ui.theme import wrap_with_apple_stepper

    _get_app()
    spin = QDoubleSpinBox()
    spin.setRange(0.5, 10.0)
    spin.setSingleStep(0.5)
    spin.setValue(3.0)

    container = wrap_with_apple_stepper(spin)
    assert spin.buttonSymbols() == QAbstractSpinBox.ButtonSymbols.NoButtons

    btns = container.findChildren(QPushButton)
    assert [b.text() for b in btns] == ["−", "+"]
    btns[1].click()
    assert spin.value() == 3.5
    btns[0].click()
    assert spin.value() == 3.0
