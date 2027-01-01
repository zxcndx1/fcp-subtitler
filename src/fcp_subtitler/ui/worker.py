"""GUI 프리징 방지용 QThread 백그라운드 워커."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from fcp_subtitler.core.models import GlossaryEntry, MotiTemplateInfo, SubtitleProfile
from fcp_subtitler.core.moti_parser import scan_motion_templates
from fcp_subtitler.core.pipeline import (
    PipelineCancelledError,
    fetch_gemini_models,
    fetch_groq_whisper_models,
    run_pipeline,
    test_gemini_connection,
    test_groq_connection,
)
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.core.stt_tinyasr import ensure_tinyasr_models


class PipelineWorker(QThread):
    """자막 생성 전체 파이프라인을 백그라운드 스레드에서 실행한다."""

    progress = Signal(int, str)
    finished_result = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        *,
        input_path: Path,
        profile: SubtitleProfile,
        output_dir: Path | None = None,
        glossary: list[GlossaryEntry] | None = None,
        raw_only: bool = False,
        settings_store: SettingsStore | None = None,
        secret_store: SecretStore | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._input_path = input_path
        self._profile = profile
        self._output_dir = output_dir
        self._glossary = glossary
        self._raw_only = raw_only
        self._settings_store = settings_store
        self._secret_store = secret_store
        self._cancel_requested = False

    def cancel(self) -> None:
        """안전한 작업 취소 플래그를 설정한다."""
        self._cancel_requested = True

    def is_cancelled(self) -> bool:
        return self._cancel_requested

    def run(self) -> None:
        try:
            result = run_pipeline(
                input_path=self._input_path,
                profile=self._profile,
                output_dir=self._output_dir,
                glossary=self._glossary,
                raw_only=self._raw_only,
                settings_store=self._settings_store,
                secret_store=self._secret_store,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_check=self.is_cancelled,
            )
            self.finished_result.emit(result)
        except PipelineCancelledError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class TemplateScanWorker(QThread):
    """Final Cut Pro 타이틀 템플릿(`.moti`) 목록을 백그라운드에서 스캔한다."""

    templates_loaded = Signal(list)

    def __init__(self, titles_dir: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self._titles_dir = titles_dir

    def run(self) -> None:
        found: list[MotiTemplateInfo] = scan_motion_templates(self._titles_dir)
        self.templates_loaded.emit(found)


class ApiTestWorker(QThread):
    """Groq / Gemini API 연결 테스트를 백그라운드에서 실행한다."""

    finished_test = Signal(str, bool, str)

    def __init__(
        self,
        *,
        provider: str,
        api_key: str,
        model: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._provider = provider
        self._api_key = api_key
        self._model = model

    def run(self) -> None:
        if self._provider == "groq":
            ok, message = test_groq_connection(self._api_key)
        else:
            ok, message = test_gemini_connection(self._api_key, self._model or "gemini-3.8-flash")
        self.finished_test.emit(self._provider, ok, message)


class ModelListWorker(QThread):
    """Groq / Gemini 계정에서 사용 가능한 모델 목록을 백그라운드에서 조회한다."""

    finished_models = Signal(str, bool, list, str)

    def __init__(self, *, provider: str, api_key: str, parent=None) -> None:
        super().__init__(parent)
        self._provider = provider
        self._api_key = api_key

    def run(self) -> None:
        if self._provider == "groq":
            ok, models, message = fetch_groq_whisper_models(self._api_key)
        else:
            ok, models, message = fetch_gemini_models(self._api_key)
        self.finished_models.emit(self._provider, ok, models, message)


class TinyAsrDownloadWorker(QThread):
    """TinyASR 오프라인 모델(`.tzf`, `silero_vad.onnx`)을 백그라운드에서 다운로드한다."""

    progress = Signal(int, str)
    finished_download = Signal(bool, str)

    def __init__(self, *, models_dir: Path, language: str = "ko", parent=None) -> None:
        super().__init__(parent)
        self._models_dir = models_dir
        self._language = language

    def run(self) -> None:
        try:
            asr_path, _ = ensure_tinyasr_models(
                self._models_dir,
                language=self._language,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
            )
            self.finished_download.emit(True, f"모델 준비 완료: {asr_path.name}")
        except Exception as exc:
            self.finished_download.emit(False, f"모델 다운로드 실패: {exc}")
