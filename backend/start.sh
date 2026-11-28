#!/bin/bash
# 兼容入口：转发到 conf/start.sh
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$SCRIPT_DIR/conf/start.sh" "$@"
