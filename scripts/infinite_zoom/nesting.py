# -*- coding: utf-8 -*-
"""
递归嵌套图模块（德罗斯特效应 / Droste effect）
把 N 张照片递归做成"图中图中图"：
    nested[i] = 照片 i，角落贴上缩小版的 nested[i+1]
最后一张按闭环规则贴回第一张，形成无限循环。
"""
from __future__ import annotations

from PIL import Image, ImageFilter

# 锚点：(中心x, 中心y, 边长比例, 旋转角度)，坐标均为相对 0~1
Anchor = tuple[float, float, float, float]

# 角落 + 边缘创意位（不含正中心，避免遮挡主体），按顺序轮换
_DEFAULT_SPOTS = [
    (0.235, 0.225, 0.0),
    (0.765, 0.235, 0.0),
    (0.225, 0.775, 0.0),
    (0.775, 0.765, 0.0),
    (0.250, 0.500, 0.0),
    (0.750, 0.500, 0.0),
    (0.500, 0.235, 0.0),
    (0.500, 0.775, 0.0),
]


def default_anchors(n: int, size: float = 0.12) -> list[Anchor]:
    """生成 n 个默认锚点，角落轮换，尺寸在小范围内轻微变化。"""
    anchors = []
    for i in range(n):
        x, y, ang = _DEFAULT_SPOTS[i % len(_DEFAULT_SPOTS)]
        # 每张尺寸轻微浮动，避免机械感
        s = size + (0.006 if i % 2 == 0 else -0.004)
        anchors.append((x, y, round(s, 4), ang))
    return anchors


def merge_anchors(n: int, custom: list[dict] | None,
                  default_size: float = 0.12,
                  base: list[Anchor] | None = None) -> list[Anchor]:
    """用户自定义锚点（可只给部分）与基底锚点合并；基底默认机械轮换。"""
    anchors = list(base) if base is not None else default_anchors(n, default_size)
    if not custom:
        return anchors
    result = list(anchors)
    for i, item in enumerate(custom[:n]):
        x, y, s, a = result[i]
        result[i] = (
            float(item.get("x", x)),
            float(item.get("y", y)),
            float(item.get("size", s)),
            float(item.get("angle", a)),
        )
    return result


def _drop_shadow(base: Image.Image, box: tuple[int, int, int, int],
                 blur: int = 7, alpha: int = 70) -> None:
    """在 base 上给指定矩形框画一层很轻的投影。"""
    x0, y0, x1, y1 = box
    shadow_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    pad = blur * 2
    tile = Image.new("RGBA",
                     (x1 - x0 + pad * 2, y1 - y0 + pad * 2),
                     (0, 0, 0, alpha))
    tile = tile.filter(ImageFilter.GaussianBlur(blur))
    shadow_layer.paste(tile, (x0 - pad + 2, y0 - pad + 3), tile)
    base.alpha_composite(shadow_layer)


def paste_small(base: Image.Image, small: Image.Image,
                anchor: Anchor, shadow: bool = False) -> Image.Image:
    """把 small 按 anchor 贴到 base 上（中心定位，支持旋转），严格保持宽高比、不拉伸。"""
    cx, cy, size_frac, angle = anchor
    W, H = base.size
    sw = max(8, int(round(W * size_frac)))
    sh = max(8, int(round(sw * H / W)))   # 与 base 同宽高比，小图绝不拉伸变形
    small_r = small.resize((sw, sh), Image.LANCZOS)
    if abs(angle) > 0.01:
        small_r = small_r.rotate(angle, expand=True, resample=Image.BICUBIC)

    px = int(round(cx * W))
    py = int(round(cy * H))
    half_w, half_h = small_r.size[0] // 2, small_r.size[1] // 2

    base_rgba = base.convert("RGBA")
    if shadow:
        _drop_shadow(base_rgba, (px - half_w, py - half_h,
                                 px + half_w, py + half_h))
    base_rgba.alpha_composite(
        small_r.convert("RGBA"), (px - half_w, py - half_h))
    return base_rgba.convert("RGB")


def build_nested(images: list[Image.Image], anchors: list[Anchor],
                 loop: bool = True, shadow: bool = True) -> list[Image.Image]:
    """
    递归构建嵌套图，返回长度 N 的列表，nested[i] 即第 i 段推近的源图。
    闭环：最后一张贴第一张（仅一层，深层在画面外，不影响一个循环的播放）。
    """
    n = len(images)
    nested: list[Image.Image | None] = [None] * n

    if loop:
        # 最后一张：贴第一张的原图（一层闭环）
        nested[n - 1] = paste_small(images[n - 1], images[0],
                                    anchors[n - 1], shadow)
    else:
        nested[n - 1] = images[n - 1].copy()

    for i in range(n - 2, -1, -1):
        nested[i] = paste_small(images[i], nested[i + 1],
                                anchors[i], shadow)
    return nested  # type: ignore[return-value]


def build_zoomout_nested(images: list[Image.Image], anchors: list[Anchor],
                         loop: bool = False, shadow: bool = False) -> list[Image.Image]:
    """
    拉远（zoom out）嵌套图：当前照片缩小退到下一张的角落，下一张显露全屏。

    Z[0] = images[0]（开头的大照片）
    Z[i] = images[i] 作为背景，角落贴上 Z[i-1]（前面所有照片递归缩小）
    闭环时再追加 Z[N] = images[0] 背景，角落贴 Z[N-1]

    返回长度：非闭环 N（N-1 段拉远，停在最后一张全屏）；闭环 N+1（N 段）。
    """
    z: list[Image.Image] = [images[0].copy()]
    for i in range(1, len(images)):
        z.append(paste_small(images[i], z[i - 1], anchors[i - 1], shadow))
    if loop:
        z.append(paste_small(images[0], z[len(images) - 1],
                             anchors[len(images) - 1], shadow))
    return z
