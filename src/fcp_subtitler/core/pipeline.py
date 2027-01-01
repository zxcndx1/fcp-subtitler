"""전체 자막 생성·교정·내보내기 파이프라인 오케스트레이터 및 API 연결 테스트 유틸."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from google import genai
from google.genai import types
from groq import Groq

from fcp_subtitler.core.audio import detect_fps, find_ffmpeg, find_ffprobe, prepare_audio_for_groq
from fcp_subtitler.core.caption_splitter import split_segments
from fcp_subtitler.core.fcpxml_builder import write_fcpxml
from fcp_subtitler.core.llm_gemini import proofread_segments
from fcp_subtitler.core.models import (
    GlossaryEntry,
    MotiStyle,
    MotiTemplateInfo,
    PipelineResult,
    SubtitleProfile,
    SubtitleSegment,
)
from fcp_subtitler.core.moti_parser import parse_moti_style, scan_motion_templates
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.core.srt_builder import normalize_segments, write_srt, write_txt
from fcp_subtitler.core.stt_groq import transcribe_with_groq
from fcp_subtitler.core.stt_tinyasr import transcribe_with_tinyasr

ProgressCallback = Callable[[int, str], None]
CancelCheck = Callable[[], bool]


class PipelineCancelledError(Exception):
    """사용자가 실행 중인 파이프라인을 취소했을 때 발생하는 예외."""


def _check_cancelled(cancel_check: CancelCheck | None) -> None:
    if cancel_check and cancel_check():
        raise PipelineCancelledError("작업이 사용자에 의해 취소되었습니다.")


def test_groq_connection(api_key: str) -> tuple[bool, str]:
    """Groq API 키 유효성과 Whisper 모델 접근 가능 여부를 확인한다."""
    key = api_key.strip()
    if not key:
        return False, "GROQ_API_KEY가 비어 있습니다."
    try:
        client = Groq(api_key=key)
        models = [m.id for m in client.models.list().data if "whisper" in m.id.lower()]
        if models:
            return True, f"연결 성공 (사용 가능 모델: {', '.join(models[:3])})"
        return True, "연결 성공 (Whisper 모델 목록이 비어 있습니다.)"
    except Exception as exc:
        return False, f"연결 실패: {exc}"


_GEMINI_EXCLUDED_MODEL_KEYWORDS = (
    "embedding",
    "imagen",
    "veo",
    "tts",
    "aqa",
    "robotics",
    "computer-use",
)


def fetch_groq_whisper_models(
    api_key: str,
    client: object | None = None,
) -> tuple[bool, list[str], str]:
    """Groq API에서 현재 계정으로 사용 가능한 Whisper STT 모델 목록을 조회한다."""
    key = api_key.strip()
    if not key and client is None:
        return False, [], "GROQ_API_KEY가 비어 있습니다."
    try:
        groq_client = client or Groq(api_key=key)
        raw_models = groq_client.models.list().data
        models = sorted(
            {
                str(m.id)
                for m in raw_models
                if getattr(m, "id", None) and "whisper" in str(m.id).lower()
            }
        )
        if not models:
            return False, [], "사용 가능한 Whisper 모델을 찾지 못했습니다."
        return True, models, f"Groq Whisper 모델 {len(models)}개를 불러왔습니다."
    except Exception as exc:
        return False, [], f"모델 목록 조회 실패: {exc}"


def fetch_gemini_models(
    api_key: str,
    client: object | None = None,
) -> tuple[bool, list[str], str]:
    """Gemini API에서 자막 교정에 적합한 텍스트/멀티모달 모델 목록을 조회한다."""
    key = api_key.strip()
    if not key and client is None:
        return False, [], "GEMINI_API_KEY가 비어 있습니다."
    try:
        gemini_client = client or genai.Client(api_key=key)
        models_set: set[str] = set()
        for model in gemini_client.models.list():
            raw_name = str(getattr(model, "name", "") or "").strip()
            if not raw_name:
                continue
            model_id = raw_name.removeprefix("models/")
            low = model_id.lower()
            if "gemini" not in low:
                continue
            if any(bad in low for bad in _GEMINI_EXCLUDED_MODEL_KEYWORDS):
                continue
            models_set.add(model_id)
        models = sorted(models_set)
        if not models:
            return False, [], "사용 가능한 Gemini 모델을 찾지 못했습니다."
        return True, models, f"Gemini 모델 {len(models)}개를 불러왔습니다."
    except Exception as exc:
        return False, [], f"모델 목록 조회 실패: {exc}"


def reexport_from_segments(
    base_segments: list[SubtitleSegment],
    profile: SubtitleProfile,
    output_dir: Path,
    project_name: str,
    *,
    apply_split: bool = True,
    raw_segments: list[SubtitleSegment] | None = None,
    raw_srt_path: Path | None = None,
    detected_fps: str | None = None,
) -> PipelineResult:
    """API 재호출 없이 분할 규칙·기호 지우기·FCP 타이틀 템플릿만 즉시 재적용해 파일을 재생성한다."""
    output_dir.mkdir(parents=True, exist_ok=True)
    effective_fps = detected_fps or profile.fps
    warnings: list[str] = []

    if apply_split:
        split_result = split_segments(base_segments, profile)
        final_segments = normalize_segments(split_result, profile)
    else:
        final_segments = normalize_segments(
            base_segments,
            profile,
            apply_wrapping=False,
            apply_symbols=False,
        )

    srt_path = write_srt(final_segments, output_dir / f"{project_name}.srt")

    txt_path: Path | None = None
    if profile.save_txt:
        txt_path = write_txt(final_segments, output_dir / f"{project_name}.txt")

    fcpxml_path: Path | None = None
    if profile.save_fcpxml:
        template, style = _resolve_template(profile)
        if profile.selected_template_path and template is None:
            warnings.append(
                f"선택한 타이틀 템플릿을 찾을 수 없어 기본 Basic Title로 생성했습니다: "
                f"{profile.selected_template_path}"
            )
        fcpxml_path = write_fcpxml(
            segments=final_segments,
            output_path=output_dir / f"{project_name}.fcpxml",
            project_name=project_name,
            fps=effective_fps,
            template=template,
            style=style,
        )

    return PipelineResult(
        raw_segments=list(raw_segments) if raw_segments is not None else list(base_segments),
        corrected_segments=list(base_segments),
        segments=final_segments,
        srt_path=srt_path,
        raw_srt_path=raw_srt_path,
        txt_path=txt_path,
        fcpxml_path=fcpxml_path,
        detected_fps=detected_fps,
        from_cache=True,
        warnings=warnings,
    )


def test_gemini_connection(api_key: str, model: str = "gemini-3.8-flash") -> tuple[bool, str]:
    """Gemini API 키 유효성을 경량 호출로 확인한다."""
    key = api_key.strip()
    if not key:
        return False, "GEMINI_API_KEY가 비어 있습니다."
    try:
        client = genai.Client(
            api_key=key,
            http_options=types.HttpOptions(
                timeout=15_000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
        response = client.models.generate_content(model=model, contents="ok")
        if getattr(response, "text", None) is not None:
            return True, f"연결 성공 ({model})"
        return True, f"연결 성공 (응답 수신: {model})"
    except Exception as exc:
        return False, f"연결 실패: {exc}"


def _resolve_template(
    profile: SubtitleProfile,
    templates_dir: Path | None = None,
) -> tuple[MotiTemplateInfo | None, MotiStyle | None]:
    """프로필에 지정된 `.moti` 템플릿 경로를 조회·파싱한다."""
    if not profile.selected_template_path:
        return None, None

    target_path = Path(profile.selected_template_path).expanduser()
    if target_path.is_file():
        for tpl in scan_motion_templates(templates_dir):
            if Path(tpl.path).resolve() == target_path.resolve():
                return tpl, parse_moti_style(target_path)
        fallback_tpl = MotiTemplateInfo(
            name=target_path.stem,
            category="사용자 지정",
            path=str(target_path),
            fcp_uid=f"file://{target_path.as_posix()}",
        )
        return fallback_tpl, parse_moti_style(target_path)

    for tpl in scan_motion_templates(templates_dir):
        if tpl.name == profile.selected_template_path:
            return tpl, parse_moti_style(Path(tpl.path))
    return None, None


def run_pipeline(
    input_path: Path,
    profile: SubtitleProfile | None = None,
    *,
    output_dir: Path | None = None,
    glossary: list[GlossaryEntry] | None = None,
    raw_only: bool = False,
    settings_store: SettingsStore | None = None,
    secret_store: SecretStore | None = None,
    groq_client: object | None = None,
    gemini_client: object | None = None,
    progress_cb: ProgressCallback | None = None,
    cancel_check: CancelCheck | None = None,
) -> PipelineResult:
    """오디오/비디오 파일로부터 `.srt`, `.raw.srt`, `.txt`, `.fcpxml`을 생성한다."""
    def emit(pct: int, msg: str) -> None:
        if progress_cb:
            progress_cb(pct, msg)

    store = settings_store or SettingsStore()
    secrets = secret_store or SecretStore()
    active_profile = profile or store.load_profile()
    active_glossary = glossary if glossary is not None else store.load_glossary()
    out_dir = output_dir or input_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = input_path.stem
    warnings: list[str] = []

    _check_cancelled(cancel_check)
    emit(5, "FFmpeg/FFprobe 환경 점검 및 FPS 감지 중...")
    ffmpeg_path = find_ffmpeg(active_profile.ffmpeg_path)
    ffprobe_path = find_ffprobe(active_profile.ffmpeg_path)
    detected_fps = detect_fps(input_path, ffprobe_path=ffprobe_path)
    effective_fps = detected_fps or active_profile.fps

    if active_profile.stt_engine == "tinyasr":
        _check_cancelled(cancel_check)

        def on_tinyasr_progress(sub_pct: int, msg: str) -> None:
            pct = 12 + int((sub_pct / 100.0) * 33)
            emit(min(45, pct), msg)

        try:
            raw_segments, from_cache = transcribe_with_tinyasr(
                input_path,
                models_dir=store.paths.tinyasr_models_dir,
                language=active_profile.language,
                threads=active_profile.tinyasr_threads,
                beam=active_profile.tinyasr_beam,
                glossary=active_glossary,
                ffmpeg_path=active_profile.ffmpeg_path,
                cache_dir=store.paths.cache_dir,
                use_cache=active_profile.use_cache,
                progress_cb=on_tinyasr_progress,
                cancel_check=cancel_check,
            )
        except InterruptedError as exc:
            raise PipelineCancelledError(str(exc)) from exc
    else:
        with tempfile.TemporaryDirectory(prefix="fcp_subtitler_") as tmp_dir:
            _check_cancelled(cancel_check)
            emit(12, "오디오 검증 및 필요 시 경량화 중...")
            prepared_audio = prepare_audio_for_groq(
                input_path,
                work_dir=Path(tmp_dir),
                ffmpeg_path=ffmpeg_path,
            )

            _check_cancelled(cancel_check)
            emit(25, "Groq Whisper API로 타임코드 자막 추출 중...")
            groq_key = "" if groq_client is not None else secrets.get_groq_api_key()
            raw_segments, from_cache = transcribe_with_groq(
                prepared_audio,
                api_key=groq_key,
                model=active_profile.groq_model,
                language=active_profile.language,
                cache_dir=store.paths.cache_dir,
                use_cache=active_profile.use_cache,
                client=groq_client,
            )

    if from_cache:
        emit(45, "로컬 STT 캐시에서 원본 자막을 불러왔습니다.")

    raw_srt_path: Path | None = None
    if active_profile.save_raw_srt:
        raw_srt_path = out_dir / f"{stem}.raw.srt"
        write_srt(raw_segments, raw_srt_path)

    _check_cancelled(cancel_check)
    if raw_only:
        corrected_segments = list(raw_segments)
        emit(75, "Gemini 교정을 생략하고 원본 자막을 후처리 중...")
    else:
        gemini_key = "" if gemini_client is not None else secrets.get_gemini_api_key()
        if not gemini_key and gemini_client is None:
            warnings.append("GEMINI_API_KEY가 없어 원본 STT 결과로 진행합니다.")
            corrected_segments = list(raw_segments)
        else:
            def on_batch(cur: int, total: int, message: str) -> None:
                pct = 45 + int((cur / max(total, 1)) * 35)
                emit(pct, message)

            try:
                corrected_segments, llm_warnings = proofread_segments(
                    raw_segments,
                    profile=active_profile,
                    glossary=active_glossary,
                    api_key=gemini_key,
                    client=gemini_client,
                    progress_cb=on_batch,
                    cancel_check=cancel_check,
                )
            except InterruptedError as exc:
                raise PipelineCancelledError(str(exc)) from exc
            warnings.extend(llm_warnings)

    _check_cancelled(cancel_check)
    emit(82, f"자막 분할({active_profile.split_mode}) 적용 중...")
    split_result = split_segments(corrected_segments, active_profile)

    emit(88, "문자 일괄 지우기, 줄바꿈 및 타임코드 정규화 중...")
    final_segments = normalize_segments(split_result, active_profile)

    srt_path = write_srt(final_segments, out_dir / f"{stem}.srt")

    txt_path: Path | None = None
    if active_profile.save_txt:
        txt_path = write_txt(final_segments, out_dir / f"{stem}.txt")

    fcpxml_path: Path | None = None
    if active_profile.save_fcpxml:
        _check_cancelled(cancel_check)
        emit(94, "Final Cut Pro 타이틀 템플릿 파싱 및 FCPXML 생성 중...")
        template, style = _resolve_template(active_profile)
        if active_profile.selected_template_path and template is None:
            warnings.append(
                f"선택한 타이틀 템플릿을 찾을 수 없어 기본 Basic Title로 생성했습니다: "
                f"{active_profile.selected_template_path}"
            )
        fcpxml_path = write_fcpxml(
            segments=final_segments,
            output_path=out_dir / f"{stem}.fcpxml",
            project_name=stem,
            fps=effective_fps,
            template=template,
            style=style,
        )

    emit(100, "완료")
    return PipelineResult(
        raw_segments=raw_segments,
        corrected_segments=corrected_segments,
        segments=final_segments,
        srt_path=srt_path,
        raw_srt_path=raw_srt_path,
        txt_path=txt_path,
        fcpxml_path=fcpxml_path,
        detected_fps=detected_fps,
        from_cache=from_cache,
        warnings=warnings,
    )
