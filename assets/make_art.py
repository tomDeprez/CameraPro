"""Draws the program's icon and the installer's pictures from the logo (a lens with the brand gradient).

Run with the project's Python: .venv\\Scripts\\python assets\\make_art.py
Writes icon.ico, installer-side.bmp and installer-small.bmp beside this file.
"""
import struct
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

HERE = Path(__file__).parent
HOT = np.array([(124, 92, 255), (255, 61, 139), (255, 138, 61)], float)  # violet, pink, orange
DARK = np.array((7, 6, 13), float)


def disc(yy, xx, cx, cy, radius):
    """Coverage (0..1, antialiased) of a disc."""
    return np.clip(radius + 0.5 - np.hypot(xx - cx, yy - cy), 0, 1)[..., None]


def logo(canvas, cx, cy, radius):
    """Paints the lens on an RGB float canvas and returns its coverage, for the icon's transparency."""
    yy, xx = np.mgrid[0 : canvas.shape[0], 0 : canvas.shape[1]] + 0.5
    t = np.clip((xx - (cx - radius)) / (2 * radius), 0, 1)[..., None] * 2
    gradient = HOT[0] * np.clip(1 - t, 0, 1) + HOT[2] * np.clip(t - 1, 0, 1) + HOT[1] * (1 - np.abs(1 - t))
    body, hole = disc(yy, xx, cx, cy, radius), disc(yy, xx, cx, cy, radius * 0.36)
    glint = disc(yy, xx, cx - radius * 0.28, cy - radius * 0.34, radius * 0.1)
    canvas[...] = canvas * (1 - body) + gradient * body
    canvas[...] = canvas * (1 - hole) + DARK * hole
    canvas[...] = canvas * (1 - glint) + 255 * glint
    return body


def encode(codec, pixels, source, target):
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels), source).reformat(format=target)
    ctx = av.CodecContext.create(codec, "w")
    ctx.width, ctx.height, ctx.pix_fmt, ctx.time_base = frame.width, frame.height, target, Fraction(1, 1)
    return b"".join(bytes(packet) for packet in ctx.encode(frame) + ctx.encode(None))


def icon(sizes=(16, 24, 32, 48, 64, 128, 256)):
    """A Windows .ico holding one PNG per size."""
    images = []
    for size in sizes:
        canvas = np.zeros((size, size, 3))
        alpha = logo(canvas, size / 2, size / 2, size * 0.47)
        rgba = np.concatenate([canvas, alpha * 255], axis=2).round().astype(np.uint8)
        images.append(encode("png", rgba, "rgba", "rgba"))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset, entries = 6 + 16 * len(images), b""
    for size, image in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    (HERE / "icon.ico").write_bytes(header + entries + b"".join(images))


def backdrop(width, height):
    """The panel's night sky: dark, with a violet, a pink and a cyan glow."""
    yy, xx = np.mgrid[0:height, 0:width] + 0.5
    canvas = np.tile(DARK, (height, width, 1))
    for (cx, cy), reach, colour, strength in (((0.1, 0.05), 0.9, HOT[0], 0.55), ((1.0, 0.75), 0.8, HOT[1], 0.4),
                                              ((0.4, 1.1), 0.7, np.array((61, 225, 255.0)), 0.25)):
        distance = np.hypot((xx / width - cx) * width, (yy / height - cy) * height) / (reach * max(width, height))
        canvas += colour * (strength * np.exp(-((distance * 2.2) ** 2)))[..., None]
    return np.clip(canvas, 0, 255)


def bitmap(name, width, height, radius, centre_y):
    canvas = backdrop(width, height)
    logo(canvas, width / 2, height * centre_y, radius)
    (HERE / name).write_bytes(encode("bmp", canvas.round().astype(np.uint8), "rgb24", "bgr24"))


def placeholder():
    """What the virtual camera shows in other programs while CameraPro is not running (the driver reads it)."""
    canvas = backdrop(1280, 720)
    logo(canvas, 640, 360, 150)
    (HERE / "placeholder.png").write_bytes(encode("png", canvas.round().astype(np.uint8), "rgb24", "rgb24"))


if __name__ == "__main__":
    placeholder()
    icon()
    bitmap("installer-side.bmp", 328, 628, 86, 0.36)   # twice the wizard's 164 x 314, for sharp high-DPI screens
    bitmap("installer-small.bmp", 110, 110, 40, 0.5)   # twice 55 x 55
    print("icon.ico, installer-side.bmp, installer-small.bmp written in", HERE)
