#!/bin/bash
# Precisa de gcc, ffmpeg, Python 3.11 ou mais novo e: pip install pytest pytest-asyncio littlefs-python
set -e
cd "$(dirname "$0")"
make -s -C ../linux
exec "${PYTHON:-python3}" -m pytest "$@"
