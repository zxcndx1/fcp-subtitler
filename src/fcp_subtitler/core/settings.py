"""macOS 표준 경로 설정, 프리셋, 용어집, 캐시 및 Keychain 시크릿 저장소."""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import keyring
from dotenv import load_dotenv
from keyring.errors import KeyringError

from fcp_subtitler.core.models import GlossaryEntry, SubtitleProfile

DEFAULT_APP_SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "FCPSubtitler"
KEYRING_SERVICE_NAME = "com.fcpsubtitler.app"
GROQ_API_KEY_NAME = "GROQ_API_KEY"
GEMINI_API_KEY_NAME = "GEMINI_API_KEY"


def _sanitize_preset_filename(name: str) -> str:
    """프리셋 이름을 안전한 파일명으로 변환한다."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned or "preset"


@dataclass(frozen=True)
class AppPaths:
    """애플리케이션 영속 저장소 경로 묶음."""

    base_dir: Path

    @property
    def settings_file(self) -> Path:
        return self.base_dir / "settings.json"

    @property
    def presets_dir(self) -> Path:
        return self.base_dir / "presets"

    @property
    def glossary_file(self) -> Path:
        return self.base_dir / "glossary.json"

    @property
    def cache_dir(self) -> Path:
        return self.base_dir / "cache"

    @property
    def tinyasr_models_dir(self) -> Path:
        return self.base_dir / "tinyasr_models"

    def ensure(self) -> None:
        """필요한 하위 디렉터리를 생성한다."""
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.presets_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.tinyasr_models_dir.mkdir(parents=True, exist_ok=True)


class SettingsStore:
    """사용자 설정(`settings.json`), 프리셋, 용어집, STT 캐시 관리."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.paths = AppPaths(base_dir=base_dir or DEFAULT_APP_SUPPORT_DIR)
        self.paths.ensure()

    def load_profile(self) -> SubtitleProfile:
        """저장된 기본 프로필을 불러오며, 없거나 손상되면 기본값을 반환한다."""
        if not self.paths.settings_file.exists():
            return SubtitleProfile()
        try:
            data = json.loads(self.paths.settings_file.read_text(encoding="utf-8"))
            return SubtitleProfile.model_validate(data)
        except (OSError, ValueError):
            return SubtitleProfile()

    def save_profile(self, profile: SubtitleProfile) -> Path:
        """기본 프로필을 `settings.json`에 저장한다."""
        self.paths.ensure()
        self.paths.settings_file.write_text(
            json.dumps(profile.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.paths.settings_file

    def _preset_path(self, name: str) -> Path:
        return self.paths.presets_dir / f"{_sanitize_preset_filename(name)}.json"

    def list_presets(self) -> list[str]:
        """저장된 프리셋 이름 목록을 정렬하여 반환한다."""
        names: list[str] = []
        if not self.paths.presets_dir.exists():
            return names
        for path in sorted(self.paths.presets_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                names.append(str(data.get("preset_name") or path.stem))
            except (OSError, ValueError):
                continue
        return sorted(set(names))

    def save_preset(self, name: str, profile: SubtitleProfile) -> Path:
        """지정한 이름으로 커스텀 프리셋을 저장한다."""
        self.paths.ensure()
        preset_profile = profile.model_copy(update={"preset_name": name})
        target = self._preset_path(name)
        target.write_text(
            json.dumps(preset_profile.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target

    def load_preset(self, name: str) -> SubtitleProfile | None:
        """이름으로 프리셋을 불러온다."""
        direct = self._preset_path(name)
        if direct.exists():
            try:
                data = json.loads(direct.read_text(encoding="utf-8"))
                return SubtitleProfile.model_validate(data)
            except (OSError, ValueError):
                return None

        for path in self.paths.presets_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("preset_name") == name:
                    return SubtitleProfile.model_validate(data)
            except (OSError, ValueError):
                continue
        return None

    def delete_preset(self, name: str) -> bool:
        """지정한 프리셋 파일을 삭제한다."""
        direct = self._preset_path(name)
        if direct.exists():
            direct.unlink()
            return True
        for path in self.paths.presets_dir.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("preset_name") == name:
                    path.unlink()
                    return True
            except (OSError, ValueError):
                continue
        return False

    def load_glossary(self) -> list[GlossaryEntry]:
        """사용자 용어집(`glossary.json`)을 불러온다."""
        if not self.paths.glossary_file.exists():
            return []
        try:
            raw = json.loads(self.paths.glossary_file.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                return []
            return [GlossaryEntry.model_validate(item) for item in raw]
        except (OSError, ValueError):
            return []

    def save_glossary(self, entries: list[GlossaryEntry]) -> Path:
        """사용자 용어집(`glossary.json`)을 저장한다."""
        self.paths.ensure()
        payload = [entry.model_dump(mode="json") for entry in entries]
        self.paths.glossary_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.paths.glossary_file

    def clear_cache(self) -> int:
        """로컬 STT 캐시 파일들을 삭제하고 삭제한 파일 개수를 반환한다."""
        if not self.paths.cache_dir.exists():
            return 0
        removed = 0
        for item in self.paths.cache_dir.iterdir():
            try:
                if item.is_file() or item.is_symlink():
                    item.unlink()
                    removed += 1
                elif item.is_dir():
                    shutil.rmtree(item)
                    removed += 1
            except OSError:
                continue
        return removed


class SecretStore:
    """macOS Keychain 우선 조회/저장 + `.env`/환경변수 폴백 시크릿 저장소."""

    def __init__(self, service_name: str = KEYRING_SERVICE_NAME, load_dotenv_file: bool = True) -> None:
        self.service_name = service_name
        if load_dotenv_file:
            load_dotenv(override=False)

    def get_secret(self, key: str) -> str:
        """Keychain에서 먼저 조회하고, 없거나 오류 시 환경변수에서 폴백 조회한다."""
        try:
            value = keyring.get_password(self.service_name, key)
            if value:
                return value.strip()
        except (KeyringError, Exception):
            pass
        return os.environ.get(key, "").strip()

    def set_secret(self, key: str, value: str) -> bool:
        """Keychain에 시크릿을 저장한다. 실패 시 False를 반환한다."""
        try:
            keyring.set_password(self.service_name, key, value.strip())
            return True
        except (KeyringError, Exception):
            return False

    def delete_secret(self, key: str) -> bool:
        """Keychain에서 시크릿을 삭제한다."""
        try:
            keyring.delete_password(self.service_name, key)
            return True
        except (KeyringError, Exception):
            return False

    def get_groq_api_key(self) -> str:
        return self.get_secret(GROQ_API_KEY_NAME)

    def get_gemini_api_key(self) -> str:
        return self.get_secret(GEMINI_API_KEY_NAME)

    def set_groq_api_key(self, value: str) -> bool:
        return self.set_secret(GROQ_API_KEY_NAME, value)

    def set_gemini_api_key(self, value: str) -> bool:
        return self.set_secret(GEMINI_API_KEY_NAME, value)
