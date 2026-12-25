"""Image maths on numpy arrays. Images are uint8 RGB, height x width x 3."""

import numpy as np
from PySide6.QtGui import QImage


def to_array(img):
    img = img.convertToFormat(QImage.Format_RGB888)
    h, w, stride = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=stride * h)
    return buf.reshape(h, stride)[:, :w * 3].reshape(h, w, 3).copy()


def to_image(arr):
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()


def yuyv_to_rgb(raw, w, h):
    d = np.frombuffer(raw, np.uint8).reshape(h, w // 2, 4).astype(np.float32)
    y = d[:, :, (0, 2)].reshape(h, w)
    u = np.repeat(d[:, :, 1], 2, axis=1) - 128
    v = np.repeat(d[:, :, 3], 2, axis=1) - 128
    y = (y - 16) * 1.164
    rgb = np.stack([y + 1.596 * v, y - 0.392 * u - 0.813 * v, y + 2.017 * u], axis=2)
    return np.clip(rgb, 0, 255).astype(np.uint8)


def gray(arr):
    a = arr.astype(np.uint16)
    return ((a[..., 0] * 77 + a[..., 1] * 150 + a[..., 2] * 29) >> 8).astype(np.float32)


def sharpness(arr):
    """How crisp the middle of the image is. Only comparable for one scene.

    Variance of the Laplacian on a half-size image: averaging 2x2 pixels first
    keeps sensor noise and JPEG blocks from counting as detail. Dividing by the
    brightness squared makes it survive a change of the LED level.
    """
    h, w = arr.shape[:2]
    g = gray(arr[h // 6:h - h // 6, w // 6:w - w // 6])
    h, w = g.shape[0] // 2 * 2, g.shape[1] // 2 * 2
    g = (g[:h:2, :w:2] + g[1:h:2, :w:2] + g[:h:2, 1:w:2] + g[1:h:2, 1:w:2]) / 4
    if min(g.shape) < 3:
        return 0.0
    lap = g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:] - 4 * g[1:-1, 1:-1]
    return float(lap.var() / (g.mean() + 8) ** 2)


def adjust(arr, brightness=0, contrast=0, saturation=0):
    """Each value runs from -100 to 100, where 0 leaves the image alone."""
    if saturation:
        g = gray(arr)[..., None]
        arr = np.clip(g + (arr - g) * (1 + saturation / 100), 0, 255).astype(np.uint8)
    if brightness or contrast:
        x = np.arange(256, dtype=np.float32)
        gain = 2.5 ** (contrast / 100)
        lut = np.clip((x - 128) * gain + 128 + brightness * 1.28, 0, 255).astype(np.uint8)
        arr = lut[arr]
    return arr


def peaking(arr, color=(255, 60, 200)):
    """Paint the sharpest edges, so the part in focus stands out."""
    g = gray(arr)
    gx = np.abs(g[1:-1, 2:] - g[1:-1, :-2])
    gy = np.abs(g[2:, 1:-1] - g[:-2, 1:-1])
    e = gx + gy
    limit = max(60.0, float(np.percentile(e[::4, ::4], 95)))
    out = arr.copy()
    out[1:-1, 1:-1][e > limit] = color
    return out


def shifted(arr, dx, dy):
    """Move an image by whole pixels. Uncovered pixels are black, mask False."""
    h, w = arr.shape[:2]
    out = np.zeros_like(arr)
    mask = np.zeros((h, w), bool)
    if abs(dx) >= w or abs(dy) >= h:
        return out, mask
    dst = np.s_[max(dy, 0):h + min(dy, 0), max(dx, 0):w + min(dx, 0)]
    src = np.s_[max(-dy, 0):h + min(-dy, 0), max(-dx, 0):w + min(-dx, 0)]
    out[dst] = arr[src]
    mask[dst] = True
    return out, mask


def difference(live, ref, dx, dy, gain):
    """Darkened live image with the changes from the reference in red."""
    moved, mask = shifted(ref, dx, dy)
    g = gray(live)
    d = np.abs(live.astype(np.int16) - moved).max(axis=2).astype(np.float32)
    # average 3x3 so single noisy pixels do not light up
    p = np.pad(d, 1, mode="edge")
    d = sum(p[y:y + d.shape[0], x:x + d.shape[1]] for y in range(3) for x in range(3)) / 9
    a = np.clip((d * gain - 40) / 80, 0, 1) * mask
    base = g * 0.45
    out = np.stack([base + (255 - base) * a, base * (1 - a) + 70 * a,
                    base * (1 - a) + 50 * a], axis=2)
    return np.clip(out, 0, 255).astype(np.uint8)


# Measured on the demo board: true matches score over 41 with up to 4 degrees of
# rotation, and wrong pictures at most 35.
ALIGN_TRUST = 38


def align(live, ref):
    """Shift (dx, dy) that lays ref on live, and a confidence.

    Phase correlation: finds sideways movement only, not rotation or scale.
    A confidence under ALIGN_TRUST means the match should not be trusted.
    """
    a, b = gray(live), gray(ref)
    a, b = a - a.mean(), b - b.mean()
    h, w = a.shape
    win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    fa, fb = np.fft.rfft2(a * win), np.fft.rfft2(b * win)
    cross = fa * np.conj(fb)
    # soft low-pass: high frequencies are mostly noise and JPEG blocks
    fy, fx = np.fft.fftfreq(h)[:, None], np.fft.rfftfreq(w)[None, :]
    corr = np.fft.irfft2(cross / (np.abs(cross) + 1e-6)
                         * np.exp(-(fx ** 2 + fy ** 2) / (2 * 0.12 ** 2)), s=(h, w))
    y, x = np.unravel_index(int(corr.argmax()), corr.shape)
    confidence = float((corr[y, x] - corr.mean()) / (corr.std() + 1e-9))
    dx = x - w if x > w // 2 else x
    dy = y - h if y > h // 2 else y
    return int(dx), int(dy), confidence
