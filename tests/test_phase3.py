"""Phase 3 단위 및 오프스크린 UI 테스트 (모델 목록 조회, 재내보내기, 비교 테이블, 프리셋 매니저)."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from fcp_subtitler.core.models import (
    MotiTemplateInfo,
    PipelineResult,
    SubtitleProfile,
    SubtitleSegment,
)
from fcp_subtitler.core.pipeline import (
    fetch_gemini_models,
    fetch_groq_whisper_models,
    reexport_from_segments,
)
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.ui.main_window import MainWindow
from fcp_subtitler.ui.settings_dialog import SettingsDialog
from fcp_subtitler.ui.subtitle_table import (
    COL_EDITED,
    COL_LENGTH,
    SubtitleCompareTable,
    format_ms_display,
)


def _get_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_fetch_groq_whisper_models_filters_and_sorts() -> None:
    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            list=lambda: SimpleNamespace(
                data=[
                    SimpleNamespace(id="llama-3.3-70b"),
                    SimpleNamespace(id="whisper-large-v3-turbo"),
                    SimpleNamespace(id="whisper-large-v3"),
                ]
            )
        )
    )
    ok, models, msg = fetch_groq_whisper_models("dummy", client=fake_client)
    assert ok is True
    assert models == ["whisper-large-v3", "whisper-large-v3-turbo"]
    assert "2개" in msg


def test_fetch_gemini_models_filters_non_text_models() -> None:
    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            list=lambda: [
                SimpleNamespace(name="models/gemini-3.8-flash"),
                SimpleNamespace(name="models/gemini-2.5-pro"),
                SimpleNamespace(name="models/gemini-embedding-001"),
                SimpleNamespace(name="models/imagen-3.0-generate"),
                SimpleNamespace(name="models/veo-2.0-generate"),
                SimpleNamespace(name="models/gemini-2.5-flash-tts"),
            ]
        )
    )
    ok, models, msg = fetch_gemini_models("dummy", client=fake_client)
    assert ok is True
    assert models == ["gemini-2.5-pro", "gemini-3.8-flash"]
    assert "2개" in msg


def test_reexport_from_segments_applies_rules_and_template_without_api(tmp_path: Path) -> None:
    tpl_path = tmp_path / "CustomTitle.moti"
    tpl_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
        <ozml version="5.13"><scene>
          <style name="스타일" id="1">
            <parameter name="서체" id="83"><font>AppleSDGothicNeo-Bold</font></parameter>
            <parameter name="크기" id="3" value="52"/>
          </style>
        </scene></ozml>""",
        encoding="utf-8",
    )

    base = [
        SubtitleSegment(
            id=1,
            start_ms=0,
            end_ms=4000,
            text="하나 둘 셋 넷 다섯 여섯 일곱.",
            raw_text="하나 둘 셋 넷 다섯 여섯 일곱.",
        )
    ]
    profile = SubtitleProfile(
        fps="29.97",
        split_mode="word",
        remove_symbols=True,
        symbols_to_remove=".",
        selected_template_path=str(tpl_path),
    )

    res = reexport_from_segments(base, profile, output_dir=tmp_path, project_name="reexp")
    assert res.from_cache is True
    assert res.srt_path and res.srt_path.is_file()
    assert res.fcpxml_path and res.fcpxml_path.is_file()
    assert len(res.segments) == 7
    assert "." not in res.srt_path.read_text(encoding="utf-8")
    fcpxml_text = res.fcpxml_path.read_text(encoding="utf-8")
    assert "AppleSDGothicNeo-Bold" in fcpxml_text
    assert "CustomTitle" in fcpxml_text

    # 인라인 편집 저장(apply_split=False)은 텍스트를 그대로 유지해야 함
    edited = [SubtitleSegment(id=1, start_ms=0, end_ms=2000, text="직접 수정함.")]
    res2 = reexport_from_segments(
        edited, profile, output_dir=tmp_path, project_name="reexp", apply_split=False
    )
    assert res2.segments[0].text == "직접 수정함."
    assert "직접 수정함." in res2.srt_path.read_text(encoding="utf-8")


def test_subtitle_compare_table_highlight_warning_edit_and_revert() -> None:
    _get_app()
    assert format_ms_display(3_723_456) == "01:02:03,456"

    table = SubtitleCompareTable()
    segs = [
        SubtitleSegment(id=1, start_ms=0, end_ms=2000, text="교정된 아주 긴 문장입니다", raw_text="원본 문장"),
        SubtitleSegment(id=2, start_ms=2100, end_ms=4000, text="같은 문장", raw_text="같은 문장"),
    ]
    table.set_segments(segs, max_chars_per_line=10, count_spaces=True)
    assert "교정됨 1개" in table.summary_label.text()
    assert "글자 수 초과 1개" in table.summary_label.text()
    assert "⚠" in table.table.item(0, COL_LENGTH).text()

    emitted: list[list[SubtitleSegment]] = []
    table.segments_edited.connect(emitted.append)

    # 인라인 수정
    table.table.item(1, COL_EDITED).setText("수정된 둘째 문장")
    assert len(emitted) == 1
    assert table.get_segments()[1].text == "수정된 둘째 문장"

    # 선택 행 원본 되돌리기
    table.table.selectRow(0)
    assert table.revert_selected_rows() == 1
    assert table.get_segments()[0].text == "원본 문장"
    table.close()


def test_settings_dialog_updates_model_dropdown_preserving_current(tmp_path: Path) -> None:
    _get_app()
    store = SettingsStore(base_dir=tmp_path)
    secrets = SecretStore(load_dotenv_file=False)
    profile = SubtitleProfile(gemini_model="gemini-3.8-flash")
    dialog = SettingsDialog(profile, [], settings_store=store, secret_store=secrets)

    dialog._on_model_list_loaded(
        "gemini",
        True,
        ["gemini-2.5-pro", "gemini-3.5-flash-lite", "gemini-3.8-flash"],
        "Gemini 모델 3개를 불러왔습니다.",
    )
    assert dialog.gemini_model_combo.count() == 3
    assert dialog.gemini_model_combo.currentText() == "gemini-3.8-flash"
    assert "3개를 불러왔습니다" in dialog.api_status_label.text()
    dialog.close()


def test_main_window_preset_manager_and_reapply(tmp_path: Path) -> None:
    _get_app()
    store = SettingsStore(base_dir=tmp_path / "app")
    secrets = SecretStore(load_dotenv_file=False)
    win = MainWindow(settings_store=store, secret_store=secrets, auto_scan_templates=False)

    tpl_path = str(tmp_path / "MyTitle.moti")
    win._on_templates_loaded(
        [MotiTemplateInfo(name="MyTitle", category="Cat", path=tpl_path, fcp_uid="~/Titles.localized/MyTitle.moti")]
    )
    win.fps_combo.setCurrentText("23.98")
    win.template_combo.setCurrentIndex(1)
    win.save_named_preset("유튜브 23.98")
    assert "유튜브 23.98" in store.list_presets()

    # 다른 값으로 변경 후 프리셋 다시 불러오기
    win.fps_combo.setCurrentText("60")
    win.template_combo.setCurrentIndex(0)
    assert win.load_named_preset("유튜브 23.98") is True
    assert win.fps_combo.currentText() == "23.98"
    assert win.template_combo.currentIndex() == 1

    # 결과 표시 및 즉시 재적용(API 미호출) 검증
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    sample_segs = [
        SubtitleSegment(id=1, start_ms=0, end_ms=3000, text="하나 둘 셋 넷", raw_text="하나 둘 셋 넷")
    ]
    res = PipelineResult(
        raw_segments=sample_segs,
        corrected_segments=sample_segs,
        segments=sample_segs,
        srt_path=out_dir / "test.srt",
        fcpxml_path=out_dir / "test.fcpxml",
    )
    win._apply_result_to_ui(res)
    win._profile = win._profile.model_copy(update={"split_mode": "word"})
    win.reapply_rules_and_template()
    assert len(win._last_result.segments) == 4
    assert win.subtitle_table.table.rowCount() == 4

    assert win.delete_named_preset("유튜브 23.98") is True
    assert store.list_presets() == []
    win.close()
