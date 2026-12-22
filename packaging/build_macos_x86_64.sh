#!/bin/sh
set -euo pipefail

# Intel Mac (x86_64) .app 번들 및 .dmg 패키징 스크립트
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="FCP Subtitler"
APP_BUNDLE="$ROOT_DIR/dist/${APP_NAME}.app"
DMG_PATH="$ROOT_DIR/dist/FCP-Subtitler-0.1.0-x86_64.dmg"

cd "$ROOT_DIR"

echo "1/4 시크릿 유출 검사 중..."
python3 scripts/check_secrets.py --all

echo "2/4 PyInstaller (x86_64) .app 빌드 중..."
uv run --with pyinstaller pyinstaller --clean --noconfirm packaging/fcp_subtitler.spec

echo "3/4 Ad-hoc 코드 서명 적용 중..."
codesign --force --deep --sign - "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"

echo "4/4 .dmg 이미지 생성 중..."
rm -f "$DMG_PATH"
STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT
cp -R "$APP_BUNDLE" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"
hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH"

echo ""
echo "✅ 패키징 완료!"
echo "  • APP: $APP_BUNDLE"
echo "  • DMG: $DMG_PATH"
