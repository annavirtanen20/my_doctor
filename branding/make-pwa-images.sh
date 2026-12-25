#!/usr/bin/env bash
# Иконки для Android (maskable) и экраны запуска для айфона из web-doctor-mark.svg.
# Нужен google-chrome. Запуск: bash branding/make-pwa-images.sh
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=frontend/public
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$OUT/splash"

# render <ширина> <высота> <размер знака в px> <файл>
render() {
  { echo '<!doctype html><style>html,body{margin:0;height:100%;background:#fff}body{display:flex;align-items:center;justify-content:center}svg{width:'"$3"'px;height:'"$3"'px}</style>'
    cat branding/web-doctor-mark.svg; } > "$TMP/p.html"
  google-chrome --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
    --user-data-dir="$TMP/profile" --window-size="$1,$2" --screenshot="$PWD/$4" "file://$TMP/p.html" 2>/dev/null
}

# Android обрезает иконку кругом: знак должен целиком лежать в центральных 80 %
render 512 512 340 "$OUT/icon-maskable-512.png"
render 192 192 128 "$OUT/icon-maskable-192.png"

# Список совпадает с IPHONE_SCREENS в frontend/src/lib/splash.ts: ширина, высота (pt), плотность
for s in "320 568 2" "375 667 2" "414 736 3" "375 812 3" "414 896 2" "414 896 3" "390 844 3" \
         "393 852 3" "402 874 3" "420 912 3" "428 926 3" "430 932 3" "440 956 3"; do
  read -r w h r <<< "$s"
  render $((w * r)) $((h * r)) $((132 * r)) "$OUT/splash/$((w * r))x$((h * r)).png"
done
