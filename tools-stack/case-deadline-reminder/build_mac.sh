#!/usr/bin/env bash
# 在 macOS 上打包 CaseDeadlineReminder.app
# 用法：bash build_mac.sh
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3.13}"

if [ ! -x ".venv/bin/python" ]; then
  echo "==> 创建 Python 3.13 虚拟环境 .venv"
  "$PYTHON_BIN" -m venv .venv
fi

echo "==> 安装依赖（仅安装到项目 .venv）"
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo "==> 清理旧构建产物"
rm -rf build dist

echo "==> PyInstaller 打包 macOS .app"
.venv/bin/python -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "CaseDeadlineReminder" \
  --icon "assets/app.icns" \
  --add-data "assets:assets" \
  --osx-bundle-identifier "com.casedeadline.reminder" \
  --collect-all rapidocr_onnxruntime \
  --collect-all onnxruntime \
  --collect-all pymupdf \
  --hidden-import docx \
  --hidden-import requests \
  --hidden-import PIL \
  --hidden-import cv2 \
  --hidden-import numpy \
  main.py

APP_PATH="dist/CaseDeadlineReminder.app"
if [ ! -d "$APP_PATH" ]; then
  echo "打包失败：未生成 $APP_PATH" >&2
  exit 1
fi

# 写入应用版本号（PyInstaller 默认生成 0.0.0）
PLIST="$APP_PATH/Contents/Info.plist"
if [ -f "$PLIST" ]; then
  for KEY in CFBundleShortVersionString CFBundleVersion; do
    /usr/libexec/PlistBuddy -c "Set :$KEY 1.5" "$PLIST" >/dev/null 2>&1 || \
      /usr/libexec/PlistBuddy -c "Add :$KEY string 1.5" "$PLIST" >/dev/null 2>&1 || true
  done
  /usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string CaseDeadlineReminder" "$PLIST" >/dev/null 2>&1 || \
    /usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName CaseDeadlineReminder" "$PLIST" >/dev/null 2>&1 || true
fi

# 本地运行做临时签名，避免 Gatekeeper 直接提示“已损坏”；正式分发请使用 Apple Developer ID 签名与公证
if command -v codesign >/dev/null 2>&1; then
  echo "==> Ad-hoc 签名 $APP_PATH"
  codesign --force --deep --sign - "$APP_PATH" >/dev/null 2>&1 || echo "提示：ad-hoc 签名未成功，可手动执行 codesign。"
fi

echo ""
echo "打包完成：$APP_PATH"
echo "启动方式：open \"$APP_PATH\""
echo "说明：数据固定保存在 ~/CaseDeadlineReminder/data.db，替换 .app 不会丢失历史数据。"
