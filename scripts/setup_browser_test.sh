#!/usr/bin/env bash
# One-time setup for tests/test_browser.py (headless Chromium via Playwright). LOCAL TOOLING ONLY; touches nothing in AWS and needs no sudo:
#  1. Playwright (Python package) into the project venv   2. Chromium into ~/.cache/ms-playwright
#  3. three system libraries Chromium needs (libnss3, libnspr4, libasound2) fetched as plain .deb files and UNPACKED under build/browser-libs
#     (nothing is installed system-wide; the test adds that folder to the browser's LD_LIBRARY_PATH). Skip step 3 if you already have them.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/pip install --default-timeout 30 --retries 5 playwright
.venv/bin/playwright install chromium
mkdir -p build/browser-libs/debs && cd build/browser-libs/debs
apt-get download libnss3 libnspr4 libasound2t64 || apt-get download libnss3 libnspr4 libasound2
for d in *.deb; do dpkg-deb -x "$d" ../root; done
echo "done: run  .venv/bin/pytest tests/test_browser.py"
