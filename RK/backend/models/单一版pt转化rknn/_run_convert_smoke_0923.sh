#!/bin/bash
set -euo pipefail
source ~/miniconda/etc/profile.d/conda.sh
conda activate rknn232
cd "/mnt/d/A-work/workSpace/上海机动车黑烟检测系统_rk/backend/models/单一版pt转化rknn"
python convert_smoke_0923.py
