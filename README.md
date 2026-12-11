# 无限缩放回忆照片模板 🎞️

把一堆照片自动做成"无限缩放 / 无限拉远（infinite zoom、德罗斯特效应 Droste）"回忆视频：当前照片自己缩小、干净利落地退到下一张的角落，下一张全屏出现，再带着前面的照片一起缩小退到第三张角落，依次递归，像把回忆一层层叠起来，温柔又有电影感。

这是一个可在**豆包**中安装使用的 Skill，丢照片即可自动出片。

## ✨ 特性

- **保持原图**：上传什么就用什么，不做胶片化、不裁剪、不拉伸，每张照片按原比例完整适配。
- **横竖都能做**：横版、竖版、方图都支持；横竖混杂时可自动分组，建议横图、竖图分开做，画面更好看。
- **智能选角**：自动分析画面，把小图放在最不抢眼的角落、避开人脸和亮点，并自动左右错开。
- **两种节奏任选**：
  - 🎵 活泼快速卡点版（`--preset fast`）：缩小利落，适合配音乐卡点；
  - 🌿 慢速舒享照片版（`--preset slow`）：节奏放慢，慢慢回味。
- **不限照片数量**：多少张都可以，按文件名或给定顺序排列。
- 默认无白边、无投影，2 倍超采样，清晰不糊。

## 📦 安装

在豆包中发送作者提供的安装提示词即可自动下载安装。也可手动把本仓库放到 Skill 目录，结构如下：

```
<skill 目录>/无限缩放回忆照片模板/
├── SKILL.md
└── scripts/
    ├── make_video.py
    └── infinite_zoom/
```

## 🚀 使用

```bash
# 快版 / 慢版二选一
python scripts/make_video.py --input <照片文件夹> --output 快版.mp4 --preset fast
python scripts/make_video.py --input <照片文件夹> --output 慢版.mp4 --preset slow

# 横竖自动分组：横图出横版、竖图出竖版
python scripts/make_video.py --input <照片文件夹> --output 成片.mp4 --split-orientation
```

## 🧩 环境依赖

- Python 3.10+、ffmpeg
- Python 库：Pillow、numpy（见 `requirements.txt`）

```bash
pip install -r requirements.txt
```

## 📄 许可

MIT License，可自由使用与分享。

作者：**翻滚吧！阿雷**
