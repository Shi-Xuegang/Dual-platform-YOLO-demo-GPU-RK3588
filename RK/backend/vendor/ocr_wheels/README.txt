本目录为 Linux (x86_64) + Python 3.10 的 RapidOCR 离线安装包。
模型已打进 rapidocr_onnxruntime wheel，安装后无需再访问公网。

在服务器（已 conda activate gpu-smoke）执行：

  cd /home/xx7x/server/backend
  pip install --no-index --find-links=vendor/ocr_wheels --no-deps \
    rapidocr-onnxruntime onnxruntime pyclipper shapely six pyyaml tqdm \
    coloredlogs flatbuffers protobuf sympy mpmath packaging humanfriendly colorama

或直接 ./start.sh（启动时会自动尝试本地安装）。

不要安装本目录以外的 numpy / opencv / pillow wheel，以免覆盖 gpu-smoke 里的 torch 依赖。
