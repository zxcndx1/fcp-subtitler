"""오디오 검증, ffmpeg/ffprobe 탐색, FPS 자동 감지 및 24MB 초과 경량 압축."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

STANDARD_FPS: tuple[str, ...] = ("23.98", "24", "25", "29.97", "30", "50", "59.94", "60")
DEFAULT_MAX_UPLOAD_BYTES = 24 * 1024 * 1024  # Groq 25MB 무료 한도 대비 안전 버퍼

SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".webm"}
SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}
SUPPORTED_MEDIA_EXTENSIONS = SUPPORTED_AUDIO_EXTENSIONS | SUPPORTED_VIDEO_EXTENSIONS


def _find_binary(name: str, custom_path: str = "") -> Path | None:
    """사용자 지정 경로 → PATH → Intel Homebrew → Apple Silicon Homebrew 순으로 바이너리를 탐색한다."""
    if custom_path:
        candidate = Path(custom_path).expanduser()
        if candidate.is_file():
            return candidate
        if candidate.is_dir() and (candidate / name).is_file():
            return candidate / name

    which_path = shutil.which(name)
    if which_path:
        return Path(which_path)

    for prefix in (Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
        candidate = prefix / name
        if candidate.is_file():
            return candidate
    return None


def find_ffmpeg(custom_path: str = "") -> Path | None:
    """시스템 `ffmpeg` 실행 파일 경로를 반환한다."""
    return _find_binary("ffmpeg", custom_path)


def find_ffprobe(custom_path: str = "") -> Path | None:
    """시스템 `ffprobe` 실행 파일 경로를 반환한다."""
    if custom_path:
        ffmpeg_candidate = Path(custom_path).expanduser()
        if ffmpeg_candidate.is_file() and ffmpeg_candidate.name == "ffmpeg":
            sibling = ffmpeg_candidate.with_name("ffprobe")
            if sibling.is_file():
                return sibling
    return _find_binary("ffprobe", custom_path)


def match_nearest_fps(raw_fps: float) -> str:
    """임의의 실수 FPS를 가장 가까운 표준 FPS 문자열로 매칭한다."""
    if raw_fps <= 0:
        return "30"
    return min(STANDARD_FPS, key=lambda item: abs(float(item) - raw_fps))


def _parse_rate_fraction(rate_str: str) -> float | None:
    """ffprobe의 `30000/1001` 같은 비율 문자열을 실수로 변환한다."""
    if not rate_str or rate_str in {"0/0", "N/A"}:
        return None
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
        except ValueError:
            return None
        if den <= 0:
            return None
        return num / den
    try:
        val = float(rate_str)
    except ValueError:
        return None
    return val if val > 0 else None


def detect_fps(media_path: Path, ffprobe_path: Path | None = None) -> str | None:
    """비디오 파일의 FPS를 `ffprobe`로 감지해 표준 FPS 문자열로 반환한다. 오디오 전용 파일은 None."""
    if media_path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS:
        return None

    probe = ffprobe_path or find_ffprobe()
    if probe is None or not media_path.is_file():
        return None

    cmd = [
        str(probe),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=r_frame_rate,avg_frame_rate",
        "-of",
        "json",
        str(media_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None

    if result.returncode != 0:
        return None

    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        return None

    streams = payload.get("streams") or []
    if not streams:
        return None

    stream = streams[0]
    for key in ("avg_frame_rate", "r_frame_rate"):
        fps_val = _parse_rate_fraction(str(stream.get(key) or ""))
        if fps_val is not None:
            return match_nearest_fps(fps_val)
    return None


def prepare_audio_for_groq(
    input_path: Path,
    work_dir: Path,
    max_bytes: int = DEFAULT_MAX_UPLOAD_BYTES,
    ffmpeg_path: Path | None = None,
) -> Path:
    """Groq STT 업로드 규격(24MB 이하 오디오)에 맞게 입력 파일을 검증 및 경량 변환한다."""
    if not input_path.is_file():
        raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {input_path}")

    size = input_path.stat().st_size
    if size <= 0:
        raise ValueError(f"입력 파일이 비어 있습니다: {input_path}")

    ext = input_path.suffix.lower()
    if ext not in SUPPORTED_MEDIA_EXTENSIONS:
        raise ValueError(f"지원하지 않는 미디어 확장자입니다: {ext}")

    # 이미 지원 오디오 포맷이고 24MB 이하이면 변환 없이 원본 사용
    if ext in SUPPORTED_AUDIO_EXTENSIONS and size <= max_bytes:
        return input_path

    ffmpeg = ffmpeg_path or find_ffmpeg()
    if ffmpeg is None:
        raise RuntimeError(
            "ffmpeg를 찾을 수 없습니다. 24MB 초과 오디오 경량화 또는 비디오 오디오 추출을 위해 "
            "ffmpeg 설치 경로를 확인해 주세요."
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    output_path = work_dir / f"{input_path.stem}_groq_16k.mp3"

    cmd = [
        str(ffmpeg),
        "-y",
        "-i",
        str(input_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "64k",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or "").strip()[-400:]
        raise RuntimeError(f"ffmpeg 오디오 경량화에 실패했습니다 (exit {result.returncode}): {detail}")

    if not output_path.is_file() or output_path.stat().st_size <= 0:
        raise RuntimeError(f"ffmpeg 출력 파일이 생성되지 않았습니다: {output_path}")

    return output_path
