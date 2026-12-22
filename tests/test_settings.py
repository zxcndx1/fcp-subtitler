"""설정, 프리셋, 용어집, 캐시 및 SecretStore 단위 테스트."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fcp_subtitler.core.models import GlossaryEntry, SubtitleProfile
from fcp_subtitler.core.settings import SecretStore, SettingsStore


def test_settings_profile_roundtrip(tmp_path: Path) -> None:
    store = SettingsStore(base_dir=tmp_path)
    default_profile = store.load_profile()
    assert default_profile.max_chars_per_line == 20
    assert default_profile.remove_fillers is True

    updated = default_profile.model_copy(
        update={
            "max_chars_per_line": 14,
            "max_lines": 1,
            "fps": "23.98",
            "remove_fillers": False,
            "symbols_to_remove": ", . ?",
        }
    )
    store.save_profile(updated)
    reloaded = store.load_profile()
    assert reloaded == updated


def test_presets_crud(tmp_path: Path) -> None:
    store = SettingsStore(base_dir=tmp_path)
    p = SubtitleProfile(max_chars_per_line=12, max_lines=1, split_mode="word")
    store.save_preset("쇼츠 1줄(12자)", p)

    assert store.list_presets() == ["쇼츠 1줄(12자)"]
    loaded = store.load_preset("쇼츠 1줄(12자)")
    assert loaded is not None
    assert loaded.max_chars_per_line == 12
    assert loaded.preset_name == "쇼츠 1줄(12자)"

    assert store.delete_preset("쇼츠 1줄(12자)") is True
    assert store.list_presets() == []


def test_glossary_and_cache_clear(tmp_path: Path) -> None:
    store = SettingsStore(base_dir=tmp_path)
    entries = [
        GlossaryEntry(source="파이널 컷", target="Final Cut Pro", note="영문 표기"),
        GlossaryEntry(target="Groq"),
    ]
    store.save_glossary(entries)
    assert store.load_glossary() == entries

    (store.paths.cache_dir / "a.json").write_text("[]", encoding="utf-8")
    (store.paths.cache_dir / "b.json").write_text("[]", encoding="utf-8")
    assert store.clear_cache() == 2
    assert list(store.paths.cache_dir.iterdir()) == []


def test_secret_store_fallback_to_env(monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_env_key")
    secrets = SecretStore(load_dotenv_file=False)
    with patch("fcp_subtitler.core.settings.keyring.get_password", side_effect=RuntimeError("locked")):
        assert secrets.get_groq_api_key() == "gsk_test_env_key"
