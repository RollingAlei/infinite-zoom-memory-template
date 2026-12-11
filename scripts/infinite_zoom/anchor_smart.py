# -*- coding: utf-8 -*-
"""
智能锚点选择：根据每张照片内容，从四个角落选最不抢眼的位置。

原则（用户口径）：缩略图不要挡人脸、避开照片亮点，放在不影响观感的角落，
按摄影审美在左上/右上/左下/右下中选择，并尽量与上一段错开。

纯 numpy 实现，不依赖 OpenCV：用肤色聚集估计人脸，用边缘/纹理、高光、
饱和度、局部对比度估计主体与亮点，对四个候选角落综合打分，取代价最小者。
"""
from __future__ import annotations

import numpy as np
from PIL import Image

# 四个候选角落中心（相对坐标），保证小图完整落在画面内、安全
_CORNERS = {
    "tl": (0.23, 0.21),
    "tr": (0.77, 0.21),
    "bl": (0.23, 0.79),
    "br": (0.77, 0.79),
}

_ANALYSIS_WIDTH = 160


def _analyze(img: Image.Image) -> dict:
    w0, h0 = img.size
    ah = max(1, int(round(h0 * (_ANALYSIS_WIDTH / w0))))
    small = img.convert("RGB").resize((_ANALYSIS_WIDTH, ah), Image.BILINEAR)
    a = np.asarray(small, dtype=np.float32) / 255.0
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    L = 0.299 * R + 0.587 * G + 0.114 * B

    # 边缘 / 纹理强度
    gx = np.zeros_like(L)
    gy = np.zeros_like(L)
    gx[:, 1:] = np.abs(np.diff(L, axis=1))
    gy[1:, :] = np.abs(np.diff(L, axis=0))
    edge = gx + gy

    # 肤色 mask（RGB 经验规则，用于估计人脸 / 皮肤聚集）
    R2, G2, B2 = R * 255, G * 255, B * 255
    skin = ((R2 > 95) & (G2 > 40) & (B2 > 20)
            & (R2 > G2) & (R2 > B2) & ((R2 - G2) > 15))

    # 高光 mask
    hi = L > 0.88

    # 饱和度（HSV 的 S）
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)

    return dict(edge=edge, skin=skin, hi=hi, sat=sat, L=L,
                aw=_ANALYSIS_WIDTH, ah=ah)


def _region_stats(an: dict, cx: float, cy: float, box_frac: float) -> dict:
    aw, ah = an["aw"], an["ah"]
    half = box_frac / 2.0
    x0 = max(0, int(round((cx - half) * aw)))
    x1 = min(aw, int(round((cx + half) * aw)))
    y0 = max(0, int(round((cy - half) * ah)))
    y1 = min(ah, int(round((cy + half) * ah)))
    if x1 <= x0 or y1 <= y0:
        return dict(edge=1.0, skin=1.0, hi=1.0, sat=1.0, contrast=1.0)

    def mean_of(key: str) -> float:
        return float(an[key][y0:y1, x0:x1].mean())

    return dict(edge=mean_of("edge"), skin=mean_of("skin"),
                hi=mean_of("hi"), sat=mean_of("sat"),
                contrast=float(an["L"][y0:y1, x0:x1].std()))


def choose_corner(img: Image.Image, box_frac: float,
                  prev: str | None, side_streak: int = 0) -> str:
    an = _analyze(img)
    keys = list(_CORNERS)
    raw = {k: _region_stats(an, _CORNERS[k][0], _CORNERS[k][1], box_frac)
           for k in keys}

    # 候选间相对归一化后加权
    weights = dict(skin=0.42, edge=0.22, hi=0.20, contrast=0.08, sat=0.08)
    cost: dict[str, float] = {}
    for k in keys:
        total = 0.0
        for metric, w in weights.items():
            vals = [raw[q][metric] for q in keys]
            denom = max(vals) or 1.0
            total += w * raw[k][metric] / denom
        if prev is not None:
            cand_side = "l" if k in ("tl", "bl") else "r"
            prev_side = "l" if prev in ("tl", "bl") else "r"
            if cand_side == prev_side:
                total += 0.08 + 0.05 * side_streak   # 同侧弱惩罚，内容接近时换边
            if k == prev:
                total += 0.12                         # 完全同角额外惩罚
        cost[k] = total
    return min(keys, key=lambda k: cost[k])


def smart_anchors(images, size: float = 0.12) -> list[tuple]:
    """
    对每张背景照片 images[i+1] 选角落（段 i 的小图落在它上面）。
    返回长度 n 的 Anchor 列表；末位为非 loop 占位。
    """
    n = len(images)
    anchors: list[tuple] = []
    prev = None
    side_streak = 0
    for i in range(n):
        if i < n - 1:
            key = choose_corner(images[i + 1], size, prev, side_streak)
            if prev is not None:
                prev_side = "l" if prev in ("tl", "bl") else "r"
                key_side = "l" if key in ("tl", "bl") else "r"
                side_streak = side_streak + 1 if key_side == prev_side else 0
            prev = key
            cx, cy = _CORNERS[key]
            s = size + (0.006 if i % 2 == 0 else -0.004)
            anchors.append((cx, cy, round(s, 4), 0.0))
        else:
            cx, cy = _CORNERS[prev or "tl"]
            anchors.append((cx, cy, size, 0.0))
    return anchors
