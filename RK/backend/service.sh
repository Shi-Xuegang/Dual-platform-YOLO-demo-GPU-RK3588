#!/bin/bash
# 兼容入口：转发到 conf/service.sh
exec "$(cd "$(dirname "$0")" && pwd)/conf/service.sh" "$@"
