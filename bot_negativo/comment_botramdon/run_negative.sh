#!/usr/bin/env sh
set -eu
BOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 -u "$BOT_DIR/negative_bot.py" "$@"
