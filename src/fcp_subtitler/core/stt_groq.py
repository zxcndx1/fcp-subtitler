"""Groq Whisper API 음성 인식(STT) 클라이언트 및 SHA-256 해시 캐시."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from groq import Groq

from fcp_subtitler.core.models import SubtitleSegment, WordToken


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """파일의 SHA-256 해시를 스트리밍으로 계산한다."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _cache_file_path(cache_dir: Path, file_hash: str, model: str, language: str) -> Path:
    safe_model = model.replace("/", "_")
    lang_tag = language or "auto"
    return cache_dir / f"{file_hash}_{safe_model}_{lang_tag}_stt.json"


def _to_ms(value: Any) -> int:
    try:
        return max(0, int(round(float(value) * 1000)))
    except (TypeError, ValueError):
        return 0


def _extract_attr_or_key(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def parse_verbose_json_segments(response: Any) -> list[SubtitleSegment]:
    """Groq `verbose_json` 응답에서 세그먼트와 단어 타임스탬프를 1-based 모델로 정규화한다."""
    raw_segments = _extract_attr_or_key(response, "segments") or []
    raw_words = _extract_attr_or_key(response, "words") or []

    parsed_words: list[WordToken] = []
    for w in raw_words:
        word_text = str(_extract_attr_or_key(w, "word", "") or "").strip()
        if not word_text:
            continue
        start_ms = _to_ms(_extract_attr_or_key(w, "start", 0.0))
        end_ms = _to_ms(_extract_attr_or_key(w, "end", start_ms / 1000.0))
        if end_ms < start_ms:
            end_ms = start_ms
        parsed_words.append(WordToken(text=word_text, start_ms=start_ms, end_ms=end_ms))

    segments: list[SubtitleSegment] = []
    for idx, seg in enumerate(raw_segments, start=1):
        text = str(_extract_attr_or_key(seg, "text", "") or "").strip()
        if not text:
            continue
        start_ms = _to_ms(_extract_attr_or_key(seg, "start", 0.0))
        end_ms = _to_ms(_extract_attr_or_key(seg, "end", start_ms / 1000.0))
        if end_ms <= start_ms:
            end_ms = start_ms + 500

        # 해당 세그먼트 시간 범위에 포함되는 단어 토큰 연결
        seg_words = [
            w for w in parsed_words if (w.start_ms >= start_ms - 50 and w.end_ms <= end_ms + 50)
        ]
        segments.append(
            SubtitleSegment(
                id=idx,
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                raw_text=text,
                words=seg_words,
            )
        )

    # segments가 비어 있고 전체 text만 내려오는 예외 응답 대응
    if not segments:
        full_text = str(_extract_attr_or_key(response, "text", "") or "").strip()
        if full_text:
            end_ms = parsed_words[-1].end_ms if parsed_words else 5000
            segments.append(
                SubtitleSegment(
                    id=1,
                    start_ms=0,
                    end_ms=max(end_ms, 500),
                    text=full_text,
                    raw_text=full_text,
                    words=parsed_words,
                )
            )
    return segments


def load_cached_segments(cache_path: Path) -> list[SubtitleSegment] | None:
    """로컬 STT 캐시 파일에서 세그먼트 목록을 불러온다."""
    if not cache_path.is_file():
        return None
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return None
        return [SubtitleSegment.model_validate(item) for item in raw]
    except (OSError, ValueError):
        return None


def save_cached_segments(cache_path: Path, segments: list[SubtitleSegment]) -> None:
    """STT 세그먼트 목록을 로컬 캐시 파일에 저장한다."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [seg.model_dump(mode="json") for seg in segments]
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def transcribe_with_groq(
    audio_path: Path,
    api_key: str,
    model: str = "whisper-large-v3-turbo",
    language: str = "ko",
    cache_dir: Path | None = None,
    use_cache: bool = True,
    max_retries: int = 3,
    client: Any = None,
) -> tuple[list[SubtitleSegment], bool]:
    """Groq Whisper API로 오디오를 전사하고 `(segments, from_cache)`를 반환한다."""
    if not audio_path.is_file():
        raise FileNotFoundError(f"전사할 오디오 파일을 찾을 수 없습니다: {audio_path}")

    cache_path: Path | None = None
    if cache_dir is not None and use_cache:
        file_hash = compute_sha256(audio_path)
        cache_path = _cache_file_path(cache_dir, file_hash, model, language)
        cached = load_cached_segments(cache_path)
        if cached is not None:
            return cached, True

    if not api_key and client is None:
        raise ValueError("GROQ_API_KEY가 설정되어 있지 않습니다.")

    groq_client = client or Groq(api_key=api_key)
    lang_param = None if language in {"", "auto", "Auto Detect"} else language

    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            with audio_path.open("rb") as audio_file:
                kwargs: dict[str, Any] = {
                    "file": (audio_path.name, audio_file.read()),
                    "model": model,
                    "response_format": "verbose_json",
                    "timestamp_granularities": ["segment", "word"],
                    "temperature": 0.0,
                }
                if lang_param:
                    kwargs["language"] = lang_param
                response = groq_client.audio.transcriptions.create(**kwargs)

            segments = parse_verbose_json_segments(response)
            if cache_path is not None:
                save_cached_segments(cache_path, segments)
            return segments, False
        except Exception as exc:
            last_error = exc
            if attempt + 1 >= max_retries:
                break
            wait_sec = 2**attempt
            # RateLimit 응답에 Retry-After 헤더가 있으면 존중
            resp = getattr(exc, "response", None)
            headers = getattr(resp, "headers", None) or {}
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after:
                try:
                    wait_sec = max(wait_sec, min(float(retry_after), 60.0))
                except ValueError:
                    pass
            time.sleep(wait_sec)

    raise RuntimeError(f"Groq Whisper STT 호출에 실패했습니다: {last_error}") from last_error
