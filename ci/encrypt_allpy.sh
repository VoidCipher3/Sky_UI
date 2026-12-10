#!/usr/bin/env bash
# 在 Sky_UI 根目錄用 Git Bash 執行：bash ci/encrypt_allpy.sh
# 每次改完 All.py 都要重跑一次，再 commit All.py.gpg
set -euo pipefail
cd "$(dirname "$0")/.."
gpg --symmetric --cipher-algo AES256 \
    --s2k-mode 3 --s2k-digest-algo SHA512 --s2k-count 65011712 \
    --yes --output All.py.gpg All.py
echo "已產生 All.py.gpg ($(wc -c < All.py.gpg) bytes)"
echo "下一步: git add All.py.gpg && git commit"
