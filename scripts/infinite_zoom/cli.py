# -*- coding: utf-8 -*-
"""
一键入口：丢一个照片文件夹（或多张照片路径），自动输出无限缩放胶片成片。

示例：
    python -m infinite_zoom.cli --input samples --output output/成片.mp4
    python -m infinite_zoom.cli --input a.jpg b.jpg c.jpg --ratio 1:1 --anchors anchors.json
    python -m infinite_zoom.cli --input samples --split-orientation
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from PIL import Image

from .anchor_smart import smart_anchors
from .film import prepare_photo, read_oriented
from .nesting import merge_anchors
from .render import render_zoomout_video

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}
RATIO_MAP = {
    "1:1": 1.0,
    "3:2": 3.0 / 2.0,
    "4:3": 4.0 / 3.0,
    "3:4": 3.0 / 4.0,
    "16:9": 16.0 / 9.0,
    "9:16": 9.0 / 16.0,
}

# 方向分组 → 对应模板比例（横图走横版、竖图走竖版、方图走 1:1）
_ORIENT_RATIO = {
    "portrait": "3:4",
    "landscape": "3:2",
    "square": "1:1",
}
_ORIENT_LABEL = {
    "portrait": "竖版",
    "landscape": "横版",
    "square": "方版",
}
# 模板比例 → 中文方向（单组渲染时显示用）
_RATIO_LABEL = {v: _ORIENT_LABEL[k] for k, v in _ORIENT_RATIO.items()}

# 两个固定版本（用户发图先问选哪版）：全屏停留统一 0.3 秒
#   fast 快版（音乐活力卡点版）：缩小快、背景稳定、只有前景缩小图沿随机"人手"路径拖动
#   slow 慢版（照片舒享版）：缩小慢、缩小图不晃动、平滑移动
PRESETS = {
    "fast": dict(seg_seconds=0.8, position_power=1.5, hand_amp=0.05, hold=0.3),
    "slow": dict(seg_seconds=1.6, position_power=1.5, hand_amp=0.0, hold=0.3),
}
PRESET_LABEL = {"fast": "快版（音乐活力卡点版）", "slow": "慢版（照片舒享版）"}


def _natural_key(p: Path) -> list:
    """自然排序：文件名里的数字按数值比较，使 _2 排在 _10 前。"""
    parts = re.split(r"(\d+)", p.name)
    return [int(s) if s.isdigit() else s.lower() for s in parts]


def _collect_inputs(inputs: list[str]) -> list[Path]:
    paths: list[Path] = []
    for raw in inputs:
        p = Path(raw)
        if p.is_dir():
            entries = (q for q in p.iterdir()
                       if q.suffix.lower() in IMAGE_EXTS)
            paths.extend(sorted(entries, key=_natural_key))
        elif p.is_file():
            paths.append(p)
        else:
            raise FileNotFoundError(f"找不到输入：{raw}")
    return paths


def _load_anchors_file(path: str | None) -> list[dict] | None:
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("anchors")
    return data


def _group_output(base: Path, label: str) -> Path:
    return base.with_name(f"{base.stem}_{label}{base.suffix}")


def _render_group(photo_paths: list[Path], ratio_key: str, args,
                  output_path: Path, work: Path,
                  label: str | None = None) -> None:
    """一组照片按指定模板比例渲染：适配（保持原图）→ 智能锚点 → 逐帧拉远。"""
    ratio = RATIO_MAP[ratio_key]
    out_w = args.out_width - (args.out_width % 2)
    out_h = int(round(out_w / ratio))
    out_h -= out_h % 2

    print(f"\n=== {label or ratio_key}（{ratio_key}）："
          f"{len(photo_paths)} 张，输出 {out_w}x{out_h} ===")

    images = []
    for i, p in enumerate(photo_paths):
        try:
            with Image.open(p) as im:
                im.load()
                prepared, _ = prepare_photo(
                    im, ratio=ratio, canvas_size=args.canvas_size,
                    grain_mode=args.grain, border_frac=args.border,
                    fit=args.fit)
        except Exception as exc:  # HEIC 等格式缺依赖时给出明确提示
            raise RuntimeError(f"无法读取 {p.name}：{exc}") from exc
        images.append(prepared)
        print(f"  [{i + 1}/{len(photo_paths)}] {p.name}  已适配（保持原图）")

    anchors = smart_anchors(images)
    custom = _load_anchors_file(args.anchors)
    if custom:
        anchors = merge_anchors(len(images), custom, base=anchors)

    seg_count = len(images) - 1
    print(f"开始渲染：{seg_count} 段拉远，{args.fps}fps ...")
    render_zoomout_video(images, anchors, out_w, out_h, args.fps,
                         args.seg_seconds, work / "frames", output_path,
                         steps=args.steps, hold_seconds=args.hold,
                         supersample=args.supersample,
                         position_power=args.position_power,
                         hand_amp_frac=args.hand_amp,
                         bg_fixed=args.bg_fixed)
    print(f"完成：{output_path}")


def build_arg_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="无限缩放胶片照片一键生成")
    ap.add_argument("--input", nargs="+", required=True,
                    help="照片文件夹，或一张/多张照片路径")
    ap.add_argument("--output", default="output/无限缩放成片.mp4", help="输出 mp4 路径")
    ap.add_argument("--ratio", default="1:1", choices=list(RATIO_MAP),
                    help="成片/照片比例，默认 1:1 正方形")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--seg-seconds", type=float, default=1.6,
                    help="每张照片拉远时长（秒），默认 1.6")
    ap.add_argument("--grain", default="auto", choices=["auto", "always", "never"],
                    help="auto=检测无颗粒才加；always=总加；never=不加")
    ap.add_argument("--steps", type=int, default=0,
                    help="抽帧台阶数，默认 0 平滑（出剪映母版，抽帧在剪映里按音乐调）；>=2 才抽帧")
    ap.add_argument("--hold", type=float, default=0.0,
                    help="每张全屏停留秒数，默认 0 不停；需要停顿再设")
    ap.add_argument("--anchors", default=None, help="自定义锚点 JSON 文件")
    ap.add_argument("--canvas-size", type=int, default=1440,
                    help="内部渲染画布宽度（像素），默认 1440")
    ap.add_argument("--out-width", type=int, default=1080,
                    help="输出视频宽度（像素），默认 1080")
    ap.add_argument("--border", type=float, default=0.0,
                    help="相纸白边占短边比例，默认 0 不加白边、干净利落")
    ap.add_argument("--fit", default="cover", choices=["cover", "contain"],
                    help="cover（默认）裁剪铺满、无模糊边无白边；contain 完整保留照片、用模糊背景填充留白")
    ap.add_argument("--bg-fixed", action=argparse.BooleanOptionalAction, default=True,
                    help="（默认开启）背景固定全屏、清晰不暗，只有前景缩小退角落，消除角落暗部放大造成的黑场；--no-bg-fixed 回到旧的统一相机透视")
    ap.add_argument("--loop", action="store_true",
                    help="做闭环（结尾回到第一张）；默认停在最后一张")
    ap.add_argument("--shadow", action="store_true",
                    help="小图加投影；默认不加、干净利落")
    ap.add_argument("--supersample", type=float, default=2.0,
                    help="渲染超采样倍数，默认 2，消除缩放走样/果冻感；设 1 关闭")
    ap.add_argument("--position-power", type=float, default=1.0,
                    help="位置移动曲线，1 线性匀速；>1（如1.5/2）大照片阶段就明显朝角落滑动，抽帧后每格都有挪动感")
    ap.add_argument("--hand-amp", type=float, default=0.0,
                    help="前景缩小图的人手拖动幅度（相对屏宽，如0.035），0 关闭；背景稳定不晃，每段随机轨迹、最终精确落在角落")
    ap.add_argument("--preset", choices=list(PRESETS), default=None,
                    help="成套版本：fast=快版（音乐活力卡点版，缩小快+前景手拖），slow=慢版（照片舒享版，缩小慢+不晃）；两版全屏均停留0.3秒")
    ap.add_argument("--split-orientation", action="store_true",
                    help="自动按横竖分组：横图走横版模板、竖图走竖版模板，分别出片")
    ap.add_argument("--work-dir", default="work", help="中间文件目录")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    started = time.time()

    if args.preset:
        for key, val in PRESETS[args.preset].items():
            setattr(args, key, val)
        print(f"使用版本：{PRESET_LABEL[args.preset]}")

    photo_paths = _collect_inputs(args.input)
    if len(photo_paths) < 2:
        print("至少需要 2 张照片才能做无限缩放。", file=sys.stderr)
        return 2

    base_out = Path(args.output)
    base_out.parent.mkdir(parents=True, exist_ok=True)

    if args.split_orientation:
        groups: dict[str, list[Path]] = {
            "portrait": [], "landscape": [], "square": []}
        for p in photo_paths:
            orient, _ = read_oriented(p)
            groups[orient].append(p)

        made: list[Path] = []
        for orient, members in groups.items():
            if len(members) < 2:
                if members:
                    names = ", ".join(p.name for p in members)
                    print(f"跳过{_ORIENT_LABEL[orient]}：仅 {len(members)} 张，"
                          f"无法做无限缩放（{names}）")
                continue
            out = _group_output(base_out, _ORIENT_LABEL[orient])
            _render_group(members, _ORIENT_RATIO[orient], args, out,
                         Path(args.work_dir) / orient,
                         label=_ORIENT_LABEL[orient])
            made.append(out)

        if not made:
            print("没有任何方向达到 2 张，无法生成。", file=sys.stderr)
            return 2
    else:
        _render_group(photo_paths, args.ratio, args, base_out,
                      Path(args.work_dir),
                      label=_RATIO_LABEL.get(args.ratio))

    print(f"\n全部完成，耗时 {time.time() - started:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
