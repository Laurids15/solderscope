import json
import shutil
import subprocess

import numpy as np
import pytest

from solderscope import shapes as sh
from solderscope import vision
from solderscope.recorder import AviRecorder
from solderscope.source import demo_board, encode_jpeg


@pytest.fixture
def board(app):
    return vision.to_array(demo_board())


def test_image_round_trip(board):
    odd = board[:101, :333]                 # a width that needs stride padding
    assert (vision.to_array(vision.to_image(odd)) == odd).all()


def test_sharpness_drops_with_blur(board):
    from PySide6.QtCore import Qt
    img = vision.to_image(board)
    values = [vision.sharpness(board)]
    for k in (2, 4, 8):
        small = img.scaled(720 // k, 560 // k, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        big = small.scaled(720, 560, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        values.append(vision.sharpness(vision.to_array(big)))
    assert values == sorted(values, reverse=True)
    assert vision.sharpness((board * .6).astype(np.uint8)) == pytest.approx(values[0], rel=.2)


def test_yuyv_colours():
    raw = bytes([81, 90, 81, 240]) * 8      # pure red in BT.601
    rgb = vision.yuyv_to_rgb(raw, 4, 4)
    assert rgb.shape == (4, 4, 3)
    assert abs(rgb[0, 0].astype(int) - (255, 0, 0)).max() < 4


@pytest.mark.parametrize("dx, dy", [(0, 0), (17, -9), (-30, 22)])
def test_align(board, dx, dy):
    rng = np.random.default_rng(0)
    a, b = board[40:520, 40:680], board[40 + dy:520 + dy, 40 + dx:680 + dx]
    noisy = np.clip(a + rng.normal(0, 4, a.shape), 0, 255).astype(np.uint8)
    x, y, conf = vision.align(noisy, b)
    assert (x, y) == (dx, dy) and conf > vision.ALIGN_TRUST
    moved, mask = vision.shifted(b, x, y)
    assert abs(moved[mask].astype(int) - a[mask]).max() == 0


def test_align_rejects_other_pictures(board):
    rng = np.random.default_rng(0)
    noise = rng.integers(0, 255, (480, 640, 3), np.uint8)
    a = board[40:520, 40:680]
    assert vision.align(noise, a)[2] < vision.ALIGN_TRUST
    assert vision.align(a[::-1, ::-1], a)[2] < vision.ALIGN_TRUST


def test_difference_shows_only_the_defect(app):
    bad, good = (vision.to_array(demo_board(d)) for d in (True, False))
    red = vision.difference(bad, good, 0, 0, 2.4)
    hot = np.argwhere(red[..., 0] > 200)
    y, x = hot.mean(axis=0) * .0125
    assert 4.5 < y < 5.1 and 4.1 < x < 4.9  # the bridge between pins 3 and 4


def test_values():
    s = sh.Shape("distance", [[0, 0], [30, 40]])
    assert sh.value(s, sh.Scale()) == "50.0 px"
    assert sh.value(s, sh.Scale(.0254, "mil")) == "50.0 mil"
    assert sh.value(s, sh.Scale(.01, "mm")) == "0.500 mm"
    assert sh.value(s, sh.Scale(.01, "µm")) == "500 µm"
    assert sh.angle(sh.Shape("angle", [[10, 0], [0, 0], [0, 10]])) == pytest.approx(90)
    assert sh.angle(sh.Shape("angle", [[-10, -1], [0, 0], [-10, 1]])) == pytest.approx(11.42, .01)


def test_shapes_round_trip_and_reject_junk():
    s = sh.Shape("arrow", [[1, 2], [3, 4]], "Ærgerlig bro")
    assert sh.load(sh.dump([s], 8.0)) == ([s], 8.0)
    for bad in ("", "[]", "{}", '{"shapes": [{"kind": "x", "pts": []}]}',
                '{"shapes": [{"kind": "text", "pts": [[NaN, 1]]}]}',
                json.dumps({"shapes": [{"kind": "angle", "pts": [[1, 2]]}]})):
        with pytest.raises(ValueError):
            sh.load(bad)


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_video_plays(app, tmp_path):
    rec = AviRecorder(tmp_path / "v.avi", 720, 560)
    jpeg = encode_jpeg(demo_board())
    for i in range(30):
        rec.add(jpeg, now=i / 12)
    rec.close()
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,nb_read_frames", "-of", "json",
         str(tmp_path / "v.avi")], capture_output=True, text=True, check=True)
    s = json.loads(out.stdout)["streams"][0]
    assert not out.stderr
    assert (s["codec_name"], s["width"], s["height"]) == ("mjpeg", 720, 560)
    assert (s["avg_frame_rate"], s["nb_read_frames"]) == ("12/1", "30")
