# -*- coding: utf-8 -*-
"""
逐帧无限拉远（zoom out）渲染——每层照片都从高清原图直接采样，清晰、无白边。

  P(anchor)              全屏照片 -> 角落小图的"世界坐标"局部矩阵
  F(t)                   推近相机（t=1 对准角落小图放大 -> t=0 看整张）
  段 i 中各照片的世界矩阵：
      照片 j : P_i @ P_{i-1} @ ... @ P_j   (j <= i)

默认 bg_fixed=True（分层铺满，根治"黑场"）：
  * 背景照片 i+1 固定全屏（矩阵 I），始终清晰、铺满、不暗、不晃；
  * 前景组沿 F(t) 从全屏平滑缩小、退到角落，运动轨迹与旧版完全一致；
  * 段末静止帧（背景全屏 + 角落小图）与旧统一相机模型逐像素相同。
  旧统一相机（背景跟随 F 从角落放大）会在过渡前半段把照片角落暗部极端放大、
  形成一大片模糊黑场，仅在需要该透视时用 --no-bg-fixed 回到旧模式。

默认 steps=0 平滑、hold=0 不停留，产出可在剪映里继续按音乐节奏抽帧的母版。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image


def _translate(tx: float, ty: float) -> np.ndarray:
    return np.array([[1, 0, tx],
                     [0, 1, ty],
                     [0, 0, 1]], dtype=np.float64)


def _scale_rotation(scale: float, theta_rad: float) -> np.ndarray:
    """各向同性缩放 + 旋转（第三行保持 [0,0,1]）。"""
    c, s = np.cos(theta_rad), np.sin(theta_rad)
    return np.array([[scale * c, -scale * s, 0],
                     [scale * s, scale * c, 0],
                     [0, 0, 1]], dtype=np.float64)


def _local_matrix(anchor, W: int, H: int) -> np.ndarray:
    """全屏照片 -> 角落小图的局部正向矩阵 P(anchor)（世界坐标）。"""
    cx, cy, size_frac, angle_deg = anchor
    oc = np.array([W / 2.0, H / 2.0], dtype=np.float64)
    target = np.array([cx * W, cy * H], dtype=np.float64)
    return (_translate(target[0], target[1])
            @ _scale_rotation(size_frac, np.radians(angle_deg))
            @ _translate(-oc[0], -oc[1]))


def _camera_forward(anchor, W: int, H: int, t: float,
                    position_power: float = 1.0) -> np.ndarray:
    """稳定推近相机 F(t)：t=1 对准角落小图放大全屏，t=0 看整张。

    反解取景中心 view，使前景小图中心沿平滑主路径移动到目标角落、无过冲；
    这里不含任何摆动，保证背景照片稳定不晃。人手拖动的不规则偏移只加在前景
    层（见 _hand_path / _draw_frame），两端 t=0/1 画面固定。
    """
    cx, cy, size_frac, angle_deg = anchor
    oc = np.array([W / 2.0, H / 2.0], dtype=np.float64)
    target = np.array([cx * W, cy * H], dtype=np.float64)
    scale = float(size_frac) ** (-t)          # log 空间线性变焦
    theta = np.radians(-angle_deg * t)
    u = 1.0 - t                               # u=0 全屏，u=1 到角落
    # 朝角落的主进度：power=1 线性；power>1 大照片阶段就明显滑动
    p = 1.0 - (1.0 - u) ** position_power
    view = target - p * (target - oc) / scale
    return (_translate(oc[0], oc[1])
            @ _scale_rotation(scale, theta)
            @ _translate(-view[0], -view[1]))


def _hand_path(seg: int, W: int, H: int, amp_frac: float):
    """生成一段"人手拖动"的平滑随机路径，返回 u -> (dx, dy, 旋转角弧度)。

    用多个低频随机正弦叠加（幅度/频率/相位都随机），再乘 sin(πu) 包络让
    两端严格归零：起点全屏、终点角落都精确不偏，中间轨迹自然、每段都不同。
    种子只由段号决定，保证同一段每次渲染可复现，不同段轨迹各不相同。
    """
    rng = np.random.RandomState(20261211 + seg * 101 + 7)
    ncomp = 3
    freqs = rng.uniform(0.6, 1.7, ncomp)
    camp = rng.uniform(-1.0, 1.0, (ncomp, 2))
    phase = rng.uniform(0.0, 2 * np.pi, (ncomp, 2))
    rot_amp_deg = rng.uniform(0.6, 1.4)
    rot_freq = rng.uniform(0.7, 1.3)
    rot_phase = rng.uniform(0.0, 2 * np.pi)
    amp = amp_frac * W

    def at(u: float):
        env = np.sin(np.pi * u)
        dx = dy = 0.0
        for k in range(ncomp):
            dx += camp[k, 0] * np.sin(2 * np.pi * freqs[k] * u + phase[k, 0])
            dy += camp[k, 1] * np.sin(2 * np.pi * freqs[k] * u + phase[k, 1])
        dx, dy = env * amp * dx, env * amp * dy
        rot = np.radians(rot_amp_deg * env
                         * np.sin(2 * np.pi * rot_freq * u + rot_phase))
        return dx, dy, rot
    return at


_IDENTITY = np.eye(3, dtype=np.float64)


def _paste_layer(canvas: Image.Image, source: Image.Image, M: np.ndarray) -> None:
    """把一张高清照片按输出矩阵 M 贴到 canvas（区域外透明，不遮挡下层）。"""
    if np.allclose(M, _IDENTITY, atol=1e-6):
        tile = source.convert("RGBA")
    else:
        inv = np.linalg.inv(M)
        data = (inv[0, 0], inv[0, 1], inv[0, 2],
                inv[1, 0], inv[1, 1], inv[1, 2])
        tile = (source.convert("RGBA")
                .transform(canvas.size, Image.AFFINE, data,
                           Image.BICUBIC, fillcolor=(0, 0, 0, 0)))
    canvas.alpha_composite(tile)


def _draw_frame(sources, anchors, P, seg: int, t: float,
                W: int, H: int, hand_at, position_power: float = 1.0,
                bg_fixed: bool = True) -> Image.Image:
    """段 i、相机参数 t 下绘制单帧：背景照片 i+1 稳定，前景组做手拖动。

    bg_fixed=False（旧统一相机）：背景跟随 F 从角落放大铺满，有连续透视。
    bg_fixed=True（分层铺满）：背景始终全屏固定、清晰不暗，只有前景组沿 F 缩小
        退到角落；避免照片角落暗部被极端放大造成的"黑场/模糊边"。
    """
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    F = _camera_forward(anchors[seg], W, H, t, position_power)

    # 背景照片 i+1：固定全屏（bg_fixed）或跟随稳定相机 F；都不参与手拖动、不晃
    _paste_layer(canvas, sources[seg + 1], _IDENTITY if bg_fixed else F)

    # 人手扰动矩阵（屏幕空间：绕屏幕中心轻微旋转 + 平移），只作用于前景组
    u = 1.0 - t
    dx, dy, rot = hand_at(u)
    oc = np.array([W / 2.0, H / 2.0])
    Hand = (_translate(dx, dy)
            @ _translate(oc[0], oc[1])
            @ _scale_rotation(1.0, rot)
            @ _translate(-oc[0], -oc[1]))

    # 前景照片 i, i-1, ..., 0，整体左乘同一 Hand，一起被人手拖动
    Wj = _IDENTITY
    for j in range(seg, -1, -1):
        Wj = Wj @ P[j]
        _paste_layer(canvas, sources[j], Hand @ F @ Wj)
    return canvas.convert("RGB")


def render_zoomout_video(images, anchors, out_w: int, out_h: int, fps: int,
                         seg_seconds: float, frame_dir: Path, output_path: Path,
                         steps: int = 0, hold_seconds: float = 0.0,
                         supersample: float = 2.0,
                         position_power: float = 1.0,
                         hand_amp_frac: float = 0.0,
                         bg_fixed: bool = True) -> Path:
    """
    从高清原图渲染连续拉远母版并编码 H.264 mp4。

    超采样 supersample：内部以该倍数的分辨率绘制，再 LANCZOS 降回输出尺寸，
    抑制逐帧仿射在高频纹理上的走样/振铃（即"果冻/扭动"感），默认 2.0。
    steps=0：平滑连续（默认，供剪映按音乐自行抽帧）；steps>=2：量化成静止台阶。
    hold_seconds：每张全屏的额外停留，默认 0 不停。
    position_power：朝角落的主进度曲线，1 线性；>1 大照片阶段就明显滑动。
    hand_amp_frac：前景缩小图的人手拖动幅度（相对屏宽），0 关闭；背景稳定不晃，
    只有前景沿随机平滑路径拖动、每段轨迹不同，两端归零、最终精确落在角落。
    """
    frame_dir.mkdir(parents=True, exist_ok=True)
    for old in frame_dir.glob("frame_*.png"):
        old.unlink()

    ss = max(1.0, float(supersample))
    iw, ih = int(round(out_w * ss)), int(round(out_h * ss))
    iw -= iw % 2
    ih -= ih % 2

    sources = [im.resize((iw, ih), Image.LANCZOS) for im in images]
    P = [_local_matrix(anchors[i], iw, ih) for i in range(len(anchors))]

    def _down(frame_img: Image.Image) -> Image.Image:
        if (iw, ih) == (out_w, out_h):
            return frame_img
        return frame_img.resize((out_w, out_h), Image.LANCZOS)

    seg_frames = max(2, int(round(seg_seconds * fps)))
    hold_frames = max(0, int(round(hold_seconds * fps)))
    n = len(sources)
    frame_no = 0

    def save_repeat(frame_img: Image.Image, repeat: int) -> None:
        nonlocal frame_no
        final = _down(frame_img)
        for _ in range(repeat):
            frame_no += 1
            final.save(frame_dir / f"frame_{frame_no:06d}.png")

    if hold_frames:
        first = Image.new("RGB", (iw, ih), (0, 0, 0))
        first.paste(sources[0], (0, 0))
        save_repeat(first, hold_frames)

    for seg in range(n - 1):
        hand_at = _hand_path(seg, iw, ih, hand_amp_frac)
        for k in range(seg_frames):
            cont = k / seg_frames
            if steps and steps >= 2:
                cont = round(cont * (steps - 1)) / (steps - 1)
            save_repeat(_draw_frame(sources, anchors, P, seg, 1.0 - cont,
                                    iw, ih, hand_at, position_power,
                                    bg_fixed), 1)
        # 段终点（t=0，下一张全屏），此时 hand 包络归零、画面稳定，按需停留
        end_frame = _draw_frame(sources, anchors, P, seg, 0.0, iw, ih,
                                hand_at, position_power, bg_fixed)
        save_repeat(end_frame, max(1, hold_frames))

    return _encode_frames(frame_dir, fps, output_path)


def _encode_frames(frame_dir: Path, fps: int, output_path: Path) -> Path:
    cmd = [
        "ffmpeg", "-y",
        "-framerate", str(fps),
        "-i", str(frame_dir / "frame_%06d.png"),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "18",
        "-movflags", "+faststart",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 编码失败：\n{proc.stderr[-2000:]}")
    return output_path
