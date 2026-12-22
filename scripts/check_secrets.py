"""Git 커밋/푸시 전 API 키 및 민감 파일 유출을 차단하는 경량 시크릿 스캐너."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 실제 키 값은 절대 로그에 출력하지 않고 패턴명만 보고한다.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Groq API Key (gsk_...)", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("Google/Gemini API Key (AIza...)", re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b")),
    (
        "GROQ_API_KEY assignment",
        re.compile(r"GROQ_API_KEY\s*=\s*['\"]?[A-Za-z0-9_\-]{12,}"),
    ),
    (
        "GEMINI_API_KEY assignment",
        re.compile(r"GEMINI_API_KEY\s*=\s*['\"]?[A-Za-z0-9_\-]{12,}"),
    ),
]

FORBIDDEN_FILENAMES = {".env", ".env.local", "secrets.json", "secrets.yaml", "secrets.yml"}
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "dist", "build"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".icns", ".dmg", ".zip", ".mp3", ".mp4", ".wav", ".pyc"}


def _get_staged_files() -> list[Path]:
    res = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return []
    return [ROOT / line.strip() for line in res.stdout.splitlines() if line.strip()]


def _get_all_project_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        # 로컬 전용 .env 파일 자체는 .gitignore로 제외되므로 --all 기본 검사 대상에서 제외
        if path.name in FORBIDDEN_FILENAMES:
            continue
        files.append(path)
    return files


def scan_files(files: list[Path], *, check_forbidden_names: bool) -> list[str]:
    findings: list[str] = []
    for path in files:
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        if check_forbidden_names and (
            path.name in FORBIDDEN_FILENAMES
            or (path.name.startswith(".env.") and path.name != ".env.example")
        ):
            findings.append(f"[금지 파일] {rel}: 민감 환경 파일은 Git에 커밋할 수 없습니다.")
            continue

        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        # 스캐너 자기 자신의 정규식 정의는 제외
        if rel.as_posix() == "scripts/check_secrets.py":
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        for line_no, line in enumerate(content.splitlines(), start=1):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(f"[시크릿 감지] {rel}:{line_no} ({label})")
    return findings


def main() -> int:
    scan_all = "--all" in sys.argv
    if scan_all:
        targets = _get_all_project_files()
        findings = scan_files(targets, check_forbidden_names=False)
    else:
        targets = _get_staged_files()
        findings = scan_files(targets, check_forbidden_names=True)

    if findings:
        print("❌ API 키 또는 민감 파일 유출 위험이 감지되어 중단되었습니다:")
        for item in findings:
            print(f"  - {item}")
        print("\n조치: 해당 파일/줄에서 실제 키를 제거하거나 .gitignore로 제외하세요.")
        return 1

    scope = "전체 프로젝트 파일" if scan_all else "스테이징된 파일"
    print(f"✅ 시크릿 검사 통과 ({scope}: {len(targets)}개 확인, 유출 위험 없음)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
