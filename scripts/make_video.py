# -*- coding: utf-8 -*-
"""
无限缩放胶片照片 · 一键入口
用法：
    python make_video.py --input <照片文件夹或多张照片> --output <成片.mp4>
其余参数见 --help。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from infinite_zoom.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
