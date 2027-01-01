"""Telegram TinyASR (`dkaraush/tinyasr`, Apache-2.0) 오프라인 INT4 STT 엔진 및 모델 관리."""

from __future__ import annotations

import array
import ctypes
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fcp_subtitler.core.audio import find_ffmpeg
from fcp_subtitler.core.models import GlossaryEntry, SubtitleSegment, WordToken

TINYASR_HF_BASE = "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models"
VAD_FILENAME = "silero_vad.onnx"
VAD_URL = f"{TINYASR_HF_BASE}/silero_vad.onnx.gz"

SENTENCE_END_CHARS = (".", "?", "!", "。", "？", "！")


@dataclass(frozen=True)
class TinyAsrPack:
    """TinyASR 언어별 모델 팩 메타데이터."""

    lang_code: str
    filename: str
    url: str
    label: str


TINYASR_PACKS: dict[str, TinyAsrPack] = {
    "ko": TinyAsrPack(
        lang_code="ko",
        filename="ko.tzf",
        url=f"{TINYASR_HF_BASE}/ko.tzf.gz",
        label="한국어 (ko.tzf, ~36MB)",
    ),
    "en": TinyAsrPack(
        lang_code="en",
        filename="en-ru-uk.tzf",
        url=f"{TINYASR_HF_BASE}/en-ru-uk.tzf.gz",
        label="영어 (en-ru-uk.tzf, ~37MB)",
    ),
    "ja": TinyAsrPack(
        lang_code="ja",
        filename="ja.tzf",
        url=f"{TINYASR_HF_BASE}/ja.tzf.gz",
        label="일본어 (ja.tzf, ~36MB)",
    ),
    "zh": TinyAsrPack(
        lang_code="zh-Hans",
        filename="zh.tzf",
        url=f"{TINYASR_HF_BASE}/zh.tzf.gz",
        label="중국어 (zh.tzf, ~36MB)",
    ),
}


def resolve_tinyasr_pack(language: str) -> TinyAsrPack:
    """앱 언어 코드(`ko`, `en`, `ja`, `zh`, `auto`)에 대응하는 TinyASR 모델 팩을 반환한다."""
    key = (language or "ko").strip().lower()
    if key in ("", "auto"):
        key = "ko"
    if key.startswith("zh"):
        key = "zh"
    return TINYASR_PACKS.get(key, TINYASR_PACKS["ko"])


def find_tinyasr_library() -> Path | None:
    """번들 또는 개발 환경의 `libtinyasr.dylib` 경로를 탐색한다."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "fcp_subtitler" / "core" / "native" / "libtinyasr.dylib")
    candidates.append(Path(__file__).resolve().parent / "native" / "libtinyasr.dylib")
    for path in candidates:
        if path.is_file():
            return path
    return None


def get_tinyasr_model_paths(models_dir: Path, language: str = "ko") -> tuple[Path, Path]:
    """`(asr_model_path, vad_model_path)` 경로 쌍을 반환한다."""
    pack = resolve_tinyasr_pack(language)
    return models_dir / pack.filename, models_dir / VAD_FILENAME


def is_tinyasr_model_ready(models_dir: Path, language: str = "ko") -> bool:
    """지정 언어의 TinyASR `.tzf` 모델과 `silero_vad.onnx`가 모두 준비되었는지 확인한다."""
    asr_path, vad_path = get_tinyasr_model_paths(models_dir, language)
    try:
        return (
            asr_path.is_file()
            and asr_path.stat().st_size > 1_000_000
            and vad_path.is_file()
            and vad_path.stat().st_size > 100_000
        )
    except OSError:
        return False


def _download_and_gunzip(
    url: str,
    dest_path: Path,
    *,
    label: str,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    timeout_sec: int = 60,
) -> Path:
    """`.gz` 모델 파일을 스트리밍 다운로드 후 압축 해제해 원자적으로 저장한다."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    gz_tmp = dest_path.with_suffix(dest_path.suffix + ".gz.tmp")
    out_tmp = dest_path.with_suffix(dest_path.suffix + ".tmp")

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "FCP-Subtitler/0.1 (TinyASR downloader)"},
        )
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            with gz_tmp.open("wb") as f_gz:
                while True:
                    if cancel_check and cancel_check():
                        raise InterruptedError("모델 다운로드가 사용자에 의해 취소되었습니다.")
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f_gz.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb and total > 0:
                        pct = min(95, int((downloaded / total) * 95))
                        mb_done = downloaded / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        progress_cb(pct, f"{label} 다운로드 중... ({mb_done:.1f}/{mb_tot:.1f} MB)")

        if progress_cb:
            progress_cb(97, f"{label} 압축 해제 중...")

        with gzip.open(gz_tmp, "rb") as src, out_tmp.open("wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)

        out_tmp.replace(dest_path)
        if progress_cb:
            progress_cb(100, f"{label} 준비 완료")
        return dest_path
    finally:
        for tmp in (gz_tmp, out_tmp):
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def ensure_tinyasr_models(
    models_dir: Path,
    language: str = "ko",
    *,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[Path, Path]:
    """필요한 TinyASR 모델(`.tzf`)과 Silero VAD(`silero_vad.onnx`)가 없으면 다운로드한다."""
    pack = resolve_tinyasr_pack(language)
    asr_path, vad_path = get_tinyasr_model_paths(models_dir, language)

    if not (vad_path.is_file() and vad_path.stat().st_size > 100_000):
        _download_and_gunzip(
            VAD_URL,
            vad_path,
            label="Silero VAD",
            progress_cb=progress_cb,
            cancel_check=cancel_check,
        )

    if not (asr_path.is_file() and asr_path.stat().st_size > 1_000_000):
        _download_and_gunzip(
            pack.url,
            asr_path,
            label=f"TinyASR {pack.label}",
            progress_cb=progress_cb,
            cancel_check=cancel_check,
        )

    return asr_path, vad_path


def decode_audio_to_pcm_f32(input_path: Path, ffmpeg_path: str = "") -> array.array:
    """`ffmpeg`로 오디오/비디오를 16 kHz 모노 float32 PCM 배열로 디코딩한다."""
    ffmpeg = find_ffmpeg(ffmpeg_path)
    if not ffmpeg:
        raise FileNotFoundError(
            "TinyASR 오프라인 전사를 위해 ffmpeg가 필요합니다. "
            "설정 > API & 시스템에서 ffmpeg 경로를 확인해 주세요."
        )

    cmd = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "f32le",
        "-acodec",
        "pcm_f32le",
        "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(f"ffmpeg 오디오 디코딩 실패: {err or '알 수 없는 오류'}")

    pcm = array.array("f")
    pcm.frombytes(res.stdout)
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm


def group_tinyasr_words_to_segments(
    words: list[WordToken],
    *,
    max_gap_ms: int = 700,
    max_duration_ms: int = 6000,
    max_words: int = 16,
) -> list[SubtitleSegment]:
    """TinyASR 단어 토큰 목록을 문장 부호·침묵 간격·길이 기준으로 `SubtitleSegment`로 묶는다."""
    if not words:
        return []

    segments: list[SubtitleSegment] = []
    bucket: list[WordToken] = []

    def _flush() -> None:
        if not bucket:
            return
        text = " ".join(w.text.strip() for w in bucket if w.text.strip()).strip()
        if not text:
            bucket.clear()
            return
        start_ms = bucket[0].start_ms
        end_ms = max(start_ms + 1, bucket[-1].end_ms)
        segments.append(
            SubtitleSegment(
                id=len(segments) + 1,
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                raw_text=text,
                words=list(bucket),
            )
        )
        bucket.clear()

    for word in words:
        token_text = word.text.strip()
        if not token_text:
            continue

        if bucket:
            gap = word.start_ms - bucket[-1].end_ms
            span = word.end_ms - bucket[0].start_ms
            if gap >= max_gap_ms or span >= max_duration_ms or len(bucket) >= max_words:
                _flush()

        bucket.append(word)
        if token_text.endswith(SENTENCE_END_CHARS):
            _flush()

    _flush()
    return segments


class _TinyAsrNative:
    """`libtinyasr.dylib` ctypes 바인딩 래퍼."""

    def __init__(self, lib_path: Path) -> None:
        self._lib = ctypes.CDLL(str(lib_path))
        lib = self._lib

        lib.tinyasr_version.argtypes = []
        lib.tinyasr_version.restype = ctypes.c_uint32

        lib.tinyasr_load_file.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_load_file.restype = ctypes.c_void_p

        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_set_threads.restype = None

        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_free.restype = None

        lib.tinyasr_file_new.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_file_new.restype = ctypes.c_void_p

        lib.tinyasr_file_set_context.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_float,
        ]
        lib.tinyasr_file_set_context.restype = None

        lib.tinyasr_file_push.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t,
        ]
        lib.tinyasr_file_push.restype = None

        lib.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_finish.restype = None

        lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_next.restype = ctypes.c_char_p

        lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_free.restype = None

    @property
    def lib(self) -> ctypes.CDLL:
        return self._lib


def _parse_tinyasr_chunk_json(raw_json: bytes | str) -> list[tuple[WordToken, bool]]:
    """`tinyasr_file_next`가 반환한 JSON 문자열을 `(WordToken, join)` 목록으로 파싱한다."""
    text = raw_json.decode("utf-8") if isinstance(raw_json, bytes) else raw_json
    data: Any = json.loads(text)
    if not isinstance(data, list):
        return []
    items: list[tuple[WordToken, bool]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        raw_text = str(item.get("text", ""))
        w_text = raw_text.strip()
        if not w_text:
            continue
        join = bool(item.get("join", False))
        start_ms = max(0, int(round(float(item.get("start", 0.0)) * 1000)))
        end_ms = max(start_ms + 1, int(round(float(item.get("end", 0.0)) * 1000)))
        items.append((WordToken(text=w_text, start_ms=start_ms, end_ms=end_ms), join))
    return items


def merge_tinyasr_tokens(raw_items: list[tuple[WordToken, bool]]) -> list[WordToken]:
    """`join: true`로 표시된 한국어 음절·서브워드 토큰을 앞 단어에 공백 없이 결합한다."""
    merged: list[WordToken] = []
    for token, join in raw_items:
        if join and merged:
            prev = merged[-1]
            merged[-1] = WordToken(
                text=f"{prev.text}{token.text}",
                start_ms=prev.start_ms,
                end_ms=max(prev.end_ms, token.end_ms),
            )
        else:
            merged.append(token)
    return merged


def _compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def transcribe_with_tinyasr(
    audio_path: Path,
    *,
    models_dir: Path,
    language: str = "ko",
    threads: int = 4,
    beam: int = 4,
    glossary: list[GlossaryEntry] | None = None,
    ffmpeg_path: str = "",
    cache_dir: Path | None = None,
    use_cache: bool = True,
    lib_path: Path | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[SubtitleSegment], bool]:
    """TinyASR 오프라인 네이티브 엔진으로 전사하고 `(segments, from_cache)`를 반환한다."""
    pack = resolve_tinyasr_pack(language)

    cache_file: Path | None = None
    if use_cache and cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        file_hash = _compute_file_sha256(audio_path)
        glossary_sig = ""
        if glossary:
            terms = ",".join(sorted({g.target.strip() for g in glossary if g.target.strip()}))
            if terms:
                glossary_sig = "_" + hashlib.sha256(terms.encode("utf-8")).hexdigest()[:8]
        cache_file = cache_dir / f"{file_hash}_tinyasr2_{pack.lang_code}_b{beam}{glossary_sig}.json"
        if cache_file.is_file():
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                return [SubtitleSegment.model_validate(item) for item in cached], True
            except (OSError, ValueError):
                pass

    resolved_lib = lib_path or find_tinyasr_library()
    if resolved_lib is None or not resolved_lib.is_file():
        raise FileNotFoundError(
            "TinyASR 네이티브 라이브러리(libtinyasr.dylib)를 찾을 수 없습니다."
        )

    asr_path, vad_path = ensure_tinyasr_models(
        models_dir,
        language=language,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )

    if progress_cb:
        progress_cb(20, "ffmpeg로 16kHz PCM 오디오 디코딩 중...")
    pcm = decode_audio_to_pcm_f32(audio_path, ffmpeg_path=ffmpeg_path)
    total_samples = len(pcm)
    if total_samples == 0:
        return [], False

    native = _TinyAsrNative(resolved_lib)
    lib = native.lib
    err_buf = ctypes.create_string_buffer(512)

    if progress_cb:
        progress_cb(30, f"TinyASR 오프라인 모델 로딩 중 ({pack.filename})...")

    models_ptr = lib.tinyasr_load_file(
        str(asr_path).encode("utf-8"),
        str(vad_path).encode("utf-8"),
        err_buf,
        len(err_buf),
    )
    if not models_ptr:
        reason = err_buf.value.decode("utf-8", errors="ignore") or "알 수 없는 오류"
        raise RuntimeError(f"TinyASR 모델 로드 실패: {reason}")

    file_ptr = None
    raw_items: list[tuple[WordToken, bool]] = []
    try:
        effective_threads = max(1, min(int(threads), os.cpu_count() or 4))
        lib.tinyasr_set_threads(models_ptr, effective_threads)

        file_ptr = lib.tinyasr_file_new(
            models_ptr,
            pack.lang_code.encode("utf-8"),
            max(0, int(beam)),
            err_buf,
            len(err_buf),
        )
        if not file_ptr:
            reason = err_buf.value.decode("utf-8", errors="ignore") or "알 수 없는 오류"
            raise RuntimeError(f"TinyASR 전사 세션 생성 실패: {reason}")

        # 사용자 용어집을 TinyASR 컨텍스트 바이어싱으로 전달 (오프라인 고유명사 인식 향상)
        if glossary:
            terms = [g.target.strip() for g in glossary if g.target.strip()]
            if terms:
                ctx_text = ", ".join(dict.fromkeys(terms))
                lib.tinyasr_file_set_context(
                    file_ptr,
                    ctx_text.encode("utf-8"),
                    None,
                    None,
                    0.0,
                )

        # 16kHz 기준 2초(32,000샘플) 청크 단위로 스트리밍 입력 및 결과 드레인
        chunk_samples = 32_000
        base_addr, _ = pcm.buffer_info()
        offset = 0
        while offset < total_samples:
            if cancel_check and cancel_check():
                raise InterruptedError("사용자가 작업을 취소했습니다.")
            count = min(chunk_samples, total_samples - offset)
            ptr = ctypes.cast(base_addr + offset * 4, ctypes.POINTER(ctypes.c_float))
            lib.tinyasr_file_push(file_ptr, ptr, count)
            offset += count

            while True:
                raw = lib.tinyasr_file_next(file_ptr)
                if not raw:
                    break
                raw_items.extend(_parse_tinyasr_chunk_json(raw))

            if progress_cb:
                pct = 35 + int((offset / total_samples) * 55)
                progress_cb(min(90, pct), f"TinyASR 오프라인 전사 중... ({int(offset / total_samples * 100)}%)")

        lib.tinyasr_file_finish(file_ptr)
        while True:
            if cancel_check and cancel_check():
                raise InterruptedError("사용자가 작업을 취소했습니다.")
            raw = lib.tinyasr_file_next(file_ptr)
            if not raw:
                break
            raw_items.extend(_parse_tinyasr_chunk_json(raw))
    finally:
        if file_ptr:
            lib.tinyasr_file_free(file_ptr)
        lib.tinyasr_free(models_ptr)

    all_words = merge_tinyasr_tokens(raw_items)
    segments = group_tinyasr_words_to_segments(all_words)

    if cache_file is not None:
        try:
            cache_file.write_text(
                json.dumps([s.model_dump(mode="json") for s in segments], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    if progress_cb:
        progress_cb(100, "TinyASR 오프라인 전사 완료")
    return segments, False
