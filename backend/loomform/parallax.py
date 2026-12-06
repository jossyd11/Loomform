"""Looping depth-parallax video. Original design, written from the idea of the effect only.

The idea: a picture plus a depth map is a pile of flat layers. Move a virtual camera in a
small closed loop and each layer slides by an amount that depends on how near it is. Near
things move a lot, far things hardly at all, and the picture seems to have depth.

How each frame is made (depth forward, colour backward):
 1. Slide every source pixel's depth to where the camera shift puts it. When two land on the
    same spot the nearer wins (a z-buffer). Spots nobody lands on are disocclusions: fill
    them from the FARTHEST neighbouring depth, because what appears behind a moved object is
    the background.
 2. For each output pixel, look up the colour at (pixel - shift for its new depth) in the
    original picture. Because step 1 settled which layer is visible, edges stay crisp and the
    holes show background colours instead of smeared foreground.
The camera path is a closed curve sampled at N points, so frame N would equal frame 0 and the
video loops without a jump."""
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import Settings


@dataclass
class ParallaxParams:
    seconds: float = 4.0
    fps: int = 30
    amplitude: float = 0.02  # camera travel as a fraction of the picture width
    path: str = "circle"  # circle | lissajous | sway
    focus: float = 0.35  # depth that stays still (0 = far, 1 = near)

    @property
    def frames(self) -> int:
        return max(2, int(round(self.seconds * self.fps)))


def camera_path(n: int, kind: str) -> np.ndarray:
    """(n, 2) offsets in [-1, 1]. Frame k uses t = 2*pi*k/n, so frame n would repeat frame 0."""
    t = 2 * np.pi * np.arange(n) / n
    if kind == "circle":
        return np.stack([np.cos(t), np.sin(t)], 1)
    if kind == "lissajous":
        return np.stack([np.sin(t), np.sin(2 * t)], 1)
    if kind == "sway":
        return np.stack([np.sin(t), np.zeros_like(t)], 1)
    raise ValueError(f"unknown camera path {kind!r}")


def _fill_far(depth: np.ndarray, valid: np.ndarray, rounds: int = 12) -> np.ndarray:
    """Give every hole the smallest depth among its valid neighbours (the background behind it)."""
    d = np.where(valid, depth, np.inf).astype(np.float32)
    for _ in range(rounds):
        holes = ~np.isfinite(d)
        if not holes.any():
            break
        padded = np.pad(d, 1, constant_values=np.inf)
        stack = np.stack([padded[1 + dy:padded.shape[0] - 1 + dy, 1 + dx:padded.shape[1] - 1 + dx]
                          for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)])
        nb = stack.min(0)
        d = np.where(holes, nb, d)
    return np.where(np.isfinite(d), d, 0.0).astype(np.float32)


def _fill_colour(img: np.ndarray, depth: np.ndarray, hole: np.ndarray, rounds: int = 96) -> np.ndarray:
    """Paint each hole with the colour of its farthest valid neighbour, spreading inward round by
    round. Works on the hole pixels only, so a thin band of holes costs little."""
    h, w = hole.shape
    out = img.astype(np.float32).reshape(-1, 3).copy()
    d = np.where(hole, np.inf, depth).astype(np.float32).reshape(-1)
    todo = np.nonzero(hole.reshape(-1))[0]
    offsets = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if (dy, dx) != (0, 0)]
    for _ in range(rounds):
        if len(todo) == 0:
            break
        ys, xs = todo // w, todo % w
        best_d = np.full(len(todo), np.inf, dtype=np.float32)
        best_i = np.full(len(todo), -1, dtype=np.int64)
        for dy, dx in offsets:
            ny, nx = ys + dy, xs + dx
            ok = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
            ni = np.where(ok, ny * w + nx, 0)
            nd = np.where(ok, d[ni], np.inf)
            better = nd < best_d
            best_d = np.where(better, nd, best_d)
            best_i = np.where(better, ni, best_i)
        got = best_i >= 0
        out[todo[got]] = out[best_i[got]]
        d[todo[got]] = best_d[got]  # becomes valid only after this whole round, so fills spread one pixel a round
        todo = todo[~got]
    return out.reshape(h, w, 3)


def render_frame(rgb: np.ndarray, depth: np.ndarray, offset: tuple[float, float], amp_px: float, focus: float) -> np.ndarray:
    h, w = depth.shape
    ys, xs = np.mgrid[0:h, 0:w]
    shift_x = offset[0] * amp_px * (depth - focus)
    shift_y = offset[1] * amp_px * (depth - focus)
    tx = np.rint(xs + shift_x).astype(np.int64)
    ty = np.rint(ys + shift_y).astype(np.int64)
    ok = (tx >= 0) & (tx < w) & (ty >= 0) & (ty < h)
    key = (ty * w + tx)[ok]
    dq = np.clip(depth[ok] * 1023, 0, 1023).astype(np.int64)
    composite = key * 1024 + dq  # sorting this orders by target pixel, then by depth
    order = np.sort(composite)
    last = np.ones(len(order), dtype=bool)
    last[:-1] = (order[:-1] // 1024) != (order[1:] // 1024)  # nearest (largest depth) of each target
    win = order[last]
    tkey, tdepth = win // 1024, (win % 1024) / 1023.0
    dt = np.zeros(h * w, dtype=np.float32)
    valid = np.zeros(h * w, dtype=bool)
    dt[tkey] = tdepth
    valid[tkey] = True
    valid = valid.reshape(h, w)
    dt = _fill_far(dt.reshape(h, w), valid)
    # colour: look back to where each output pixel came from
    sx = np.clip(xs - offset[0] * amp_px * (dt - focus), 0, w - 1.001)
    sy = np.clip(ys - offset[1] * amp_px * (dt - focus), 0, h - 1.001)
    x0, y0 = sx.astype(np.int64), sy.astype(np.int64)
    fx, fy = (sx - x0)[..., None], (sy - y0)[..., None]
    a, b = rgb[y0, x0].astype(np.float32), rgb[y0, x0 + 1].astype(np.float32)
    c, d = rgb[y0 + 1, x0].astype(np.float32), rgb[y0 + 1, x0 + 1].astype(np.float32)
    out = (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy
    if not valid.all():  # what a moved object uncovers was never in the picture: use the background beside it
        out = _fill_colour(out, dt, ~valid)
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def render_frames(rgb: np.ndarray, depth: np.ndarray, params: ParallaxParams):
    """Yield the frames of one loop."""
    h, w = depth.shape
    amp = params.amplitude * w
    for off in camera_path(params.frames, params.path):
        yield render_frame(rgb, depth, (float(off[0]), float(off[1])), amp, params.focus)


def loop_seam_ratio(first: np.ndarray, second: np.ndarray, last: np.ndarray) -> float:
    """How big is the jump from the last frame back to the first, compared with a normal step?
    About 1.0 means the loop is seamless. Large means a visible jump."""
    step = np.abs(first.astype(np.float32) - second.astype(np.float32)).mean()
    seam = np.abs(last.astype(np.float32) - first.astype(np.float32)).mean()
    return float(seam / max(step, 1e-6))


class VideoError(RuntimeError):
    pass


def encode_mp4(settings: Settings, frames, width: int, height: int, fps: int, timeout: int = 600) -> bytes:
    """Pipe raw frames into ffmpeg. Width and height must be even (H.264 4:2:0)."""
    if width % 2 or height % 2:
        raise VideoError("width and height must be even")
    with tempfile.TemporaryDirectory(prefix="lf-video-") as tmp:
        out = Path(tmp) / "loop.mp4"
        quality = ["-crf", "20", "-preset", "medium"] if settings.ffmpeg_vcodec == "libx264" else []
        cmd = [settings.ffmpeg_cmd, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{width}x{height}", "-r", str(fps), "-i", "-", "-an", "-c:v", settings.ffmpeg_vcodec, *quality,
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
        try:
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        except FileNotFoundError as e:
            raise VideoError("ffmpeg is not installed on this server") from e
        try:
            for f in frames:
                p.stdin.write(np.ascontiguousarray(f).tobytes())
            p.stdin.close()
            err = p.stderr.read().decode(errors="replace")
            if p.wait(timeout) != 0 or not out.exists():
                raise VideoError(f"ffmpeg failed: {err[-300:]}")
        except (BrokenPipeError, subprocess.TimeoutExpired) as e:
            p.kill()
            raise VideoError("ffmpeg stopped unexpectedly") from e
        return out.read_bytes()
