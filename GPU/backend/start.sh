#!/bin/bash
# 兼容入口：转发到 conf/start.sh
exec "$(cd "$(dirname "$0")" && pwd)/conf/start.sh" "$@"
