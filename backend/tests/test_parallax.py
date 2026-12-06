import json
import subprocess

import numpy as np
import pytest

from ffmpeg_env import tools
from loomform import parallax
from loomform.parallax import ParallaxParams, camera_path, encode_mp4, loop_seam_ratio, render_frame, render_frames


def scene(w=160, h=120):
    """A textured far wall with a near square on it (near = bright depth)."""
    rng = np.random.default_rng(4)
    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    rgb[:] = (60, 80, 110)
    rgb += rng.integers(0, 40, rgb.shape, dtype=np.uint8)
    rgb[40:80, 60:100] = (220, 60, 50)
    rgb[45:75, 65:95] += rng.integers(0, 30, (30, 30, 3), dtype=np.uint8)
    depth = np.full((h, w), 0.1, dtype=np.float32)
    depth[40:80, 60:100] = 0.9
    return rgb, depth


def centroid_x(frame, color=(220, 60, 50), tol=60):
    m = np.abs(frame.astype(int) - np.array(color)).sum(-1) < tol
    return np.nonzero(m)[1].mean()


def test_paths_are_closed_loops_with_distinct_frames():
    for kind in ("circle", "lissajous", "sway"):
        p = camera_path(60, kind)
        assert p.shape == (60, 2) and np.abs(p).max() <= 1.0001
        step = np.linalg.norm(p[1] - p[0])
        assert np.linalg.norm(p[0] - p[-1]) == pytest.approx(step, rel=0.35)  # frame 59 -> 0 is a normal step, not a jump
    with pytest.raises(ValueError):
        camera_path(10, "spiral")


def test_near_objects_move_more_than_far_ones_and_the_picture_stays_whole():
    rgb, depth = scene()
    still = render_frame(rgb, depth, (0.0, 0.0), 10.0, 0.35)
    left = render_frame(rgb, depth, (-1.0, 0.0), 10.0, 0.35)
    right = render_frame(rgb, depth, (1.0, 0.0), 10.0, 0.35)
    assert np.abs(still.astype(int) - rgb.astype(int)).max() <= 1  # no camera shift: unchanged
    near_move = centroid_x(right) - centroid_x(left)
    assert near_move == pytest.approx(2 * 10.0 * (0.9 - 0.35), abs=2.5)  # the near square slides by amp * (depth - focus)
    far_a = right[10:20, 10:20].astype(int)
    far_b = left[10:20, 10:20].astype(int)
    assert np.abs(far_a - far_b).mean() < 40  # the far wall moves little, so it still looks like the same wall
    assert right.shape == rgb.shape and right.dtype == np.uint8


def test_disocclusions_show_background_not_smeared_foreground():
    rgb, depth = scene()
    out = render_frame(rgb, depth, (1.0, 0.0), 12.0, 0.35)
    # the strip the square vacated (left of its new place) must be wall-coloured (blueish), not the square's red
    x_new = int(centroid_x(out))
    strip = out[50:70, x_new - 30:x_new - 22].astype(int)
    assert (strip[..., 2] > strip[..., 0]).mean() > 0.9


def test_the_loop_is_seamless():
    rgb, depth = scene()
    p = ParallaxParams(seconds=2, fps=24, amplitude=0.04)
    frames = list(render_frames(rgb, depth, p))
    assert len(frames) == 48
    ratio = loop_seam_ratio(frames[0], frames[1], frames[-1])
    assert 0.5 < ratio < 1.6, ratio  # last -> first is an ordinary step
    jump = np.abs(frames[24].astype(float) - frames[0].astype(float)).mean()  # opposite sides of the loop differ clearly
    assert jump > 5 * np.abs(frames[1].astype(float) - frames[0].astype(float)).mean() * 0.3


def test_depth_edge_cases_do_not_crash():
    rgb = np.zeros((20, 30, 3), dtype=np.uint8)
    for d in (np.zeros((20, 30), np.float32), np.ones((20, 30), np.float32), np.random.default_rng(1).random((20, 30)).astype(np.float32)):
        assert render_frame(rgb, d, (1.0, 1.0), 50.0, 0.5).shape == rgb.shape


@pytest.mark.skipif(tools() is None, reason="ffmpeg is not installed (set LOOMFORM_TEST_FFMPEG_DIR)")
def test_mp4_is_valid_h264_with_the_right_length_and_loops(settings):
    ff, probe = tools()
    settings.ffmpeg_cmd = ff
    rgb, depth = scene(160, 120)
    p = ParallaxParams(seconds=2, fps=24, amplitude=0.04)
    data = encode_mp4(settings, render_frames(rgb, depth, p), 160, 120, 24)
    assert data[4:8] == b"ftyp" and len(data) > 2000
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
        f.write(data)
    out = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                          "stream=codec_name,pix_fmt,width,height,nb_read_frames,r_frame_rate", "-of", "json", f.name],
                         capture_output=True, text=True, check=True).stdout
    os.unlink(f.name)
    s = json.loads(out)["streams"][0]
    assert s["codec_name"] == "h264" and s["pix_fmt"] == "yuv420p" and (s["width"], s["height"]) == (160, 120)
    assert int(s["nb_read_frames"]) == 48 and s["r_frame_rate"] == "24/1"


def test_encoder_errors_are_clear(settings):
    settings.ffmpeg_cmd = "/nonexistent/ffmpeg"
    with pytest.raises(parallax.VideoError, match="not installed"):
        encode_mp4(settings, iter([]), 16, 16, 24)
    with pytest.raises(parallax.VideoError, match="even"):
        encode_mp4(settings, iter([]), 15, 16, 24)
