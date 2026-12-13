# -*- coding: utf-8 -*-
"""
照片适配模块（不做任何胶片风格化，保持用户原图）
职责：把任意宽高比的照片适配到统一画布。默认 fit="cover"：等比放大后中心
  裁剪、铺满整个画框，没有任何模糊边/白边/拉伸，比例不一致时只裁掉照片边缘；
  fit="contain" 为备用：完整保留照片不裁剪，比例不一致时才用同款照片模糊压暗
  填充留白。照片比例与画布一致时直接铺满、等同原图。
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageFilter, ImageOps

# 模糊背景参数（仅用于照片比例与画布不一致时的留白填充）
BG_BLUR_RADIUS = 24
BG_DARKEN = 0.62


def _cover_resize(im: Image.Image, W: int, H: int) -> Image.Image:
    """等比缩放使照片 cover 铺满 W×H，再中心裁掉超出部分（用于模糊背景）。"""
    r = im.width / im.height
    R = W / H
    if r > R:
        nh, nw = H, max(1, int(round(H * r)))
    else:
        nw, nh = W, max(1, int(round(W / r)))
    resized = im.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - W) // 2, (nh - H) // 2
    return resized.crop((left, top, left + W, top + H))


def _contain_resize(im: Image.Image, W: int, H: int) -> Image.Image:
    """等比缩放使照片完整 contain 进 W×H（不裁剪、不拉伸）。"""
    r = im.width / im.height
    R = W / H
    if r > R:
        nw, nh = W, max(1, int(round(W / r)))
    else:
        nh, nw = H, max(1, int(round(H * r)))
    return im.resize((nw, nh), Image.LANCZOS)


def build_card(im: Image.Image, W: int, H: int, fit: str = "cover") -> Image.Image:
    """把照片适配到统一 W×H 卡片。

    fit="cover"（默认）：等比放大后中心裁剪、铺满整个画框，没有任何模糊边/白边；
        比例不一致时只裁掉照片边缘，不拉伸、不留空。
    fit="contain"（备用）：完整保留照片不裁剪，比例不一致时用同款照片模糊压暗填充留白。
    """
    if fit == "cover":
        return _cover_resize(im, W, H)

    # 比例一致：直接铺满，等同原图，不引入模糊
    if abs(im.width / im.height - W / H) < 1e-3:
        return im.resize((W, H), Image.LANCZOS)

    bg = _cover_resize(im, W, H).filter(ImageFilter.GaussianBlur(BG_BLUR_RADIUS))
    bg_arr = (np.asarray(bg, dtype=np.float32) * BG_DARKEN
              ).clip(0, 255).astype(np.uint8)
    card = Image.fromarray(bg_arr)
    fg = _contain_resize(im, W, H)
    card.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return card


def add_paper_border(img: Image.Image, border_frac: float = 0.0,
                     color=(245, 243, 238)) -> Image.Image:
    """加一圈相纸白边；border_frac<=0（默认）原样返回。"""
    if border_frac <= 0:
        return img
    w, h = img.size
    b = int(round(min(w, h) * border_frac))
    canvas = Image.new("RGB", (w + 2 * b, h + 2 * b), color)
    canvas.paste(img, (b, b))
    return canvas


def read_oriented(path) -> tuple[str, Image.Image]:
    """
    打开照片并应用 EXIF 方向，返回 (方向, 转正后的图像)。
    方向以"视觉上正确"的宽高比判定，而非文件像素：
      'portrait' 竖图 / 'landscape' 横图 / 'square' 方图。
    """
    with Image.open(path) as im:
        im.load()
        t = ImageOps.exif_transpose(im)
    w, h = t.size
    if h > w:
        orient = "portrait"
    elif w > h:
        orient = "landscape"
    else:
        orient = "square"
    return orient, t


def prepare_photo(img: Image.Image, ratio: float, canvas_size: int,
                  grain_mode: str = "never", border_frac: float = 0.0,
                  fit: str = "cover", rng=None) -> tuple[Image.Image, dict]:
    """
    单张照片适配（不胶片化、保持原图）：
    转 RGB -> 生成统一尺寸卡片（默认 cover 裁剪铺满、无填充；contain 才用模糊背景）-> 可选白边。
    grain_mode 仅为兼容旧入口保留，不再产生任何风格处理。
    """
    W = canvas_size
    H = int(round(canvas_size / ratio))

    # 应用 EXIF 方向（如横像素 + orientation 8 的竖构图照片），保证人物朝向正确
    img = ImageOps.exif_transpose(img)
    card = build_card(img.convert("RGB"), W, H, fit)
    card = add_paper_border(card, border_frac)
    if card.size != (W, H):
        card = card.resize((W, H), Image.LANCZOS)

    return card, {"grain_added": False}
