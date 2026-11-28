"""Alerts: a banner with the viewer's name drawn over the lives, and a jingle, when someone
follows, subscribes, gifts subscriptions, raids or cheers.

The jingles are synthesised here (slide whistle, xylophone, boing): nothing is borrowed from
a cartoon or a song. To use your own sound for a kind of alert, put a file named after it
(follow, sub, gift, raid or bits, as .wav, .mp3 or .ogg) in the "sounds" folder beside the settings.
"""
import threading
import time
from collections import deque
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from scenes import HOT, even, planes, yuv

RATE = 48000
SHOWN = 5.5  # seconds a banner stays
KINDS = {  # kind -> the line above the name
    "follow": "Nouveau follow", "sub": "Nouvel abonnement", "gift": "Abonnements offerts",
    "raid": "Raid", "bits": "Bits", "present": "Cadeau",  # present: a TikTok gift (a rose, a lion...)
}
FONTS = ("C:/Windows/Fonts/seguibl.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf")


def font(size):
    for path in FONTS:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def banner(title, name, width):
    """The banner as RGBA: a gradient pill, the kind of alert above, the name in large letters."""
    height = even(width * 0.2)
    ramp = np.linspace(0, 2, width)[None, :, None]
    first, second = np.clip(1 - ramp, 0, 1), np.clip(ramp - 1, 0, 1)
    colours = np.array(HOT[0]) * first + np.array(HOT[2]) * second + np.array(HOT[1]) * (1 - first - second)
    pill = Image.fromarray(np.broadcast_to(colours, (height, width, 3)).astype(np.uint8)).convert("RGBA")
    shape = Image.new("L", (width, height), 0)
    edge = max(2, height // 22)
    ImageDraw.Draw(shape).rounded_rectangle((0, 0, width - 1, height - 1), height // 2, fill=255)
    pill.putalpha(shape)
    draw = ImageDraw.Draw(pill)
    draw.rounded_rectangle((edge // 2, edge // 2, width - 1 - edge // 2, height - 1 - edge // 2), height // 2,
                           outline=(255, 255, 255, 255), width=edge)
    draw.text((width / 2, height * 0.27), title, font=font(round(height * 0.2)), anchor="mm",
              fill="white", stroke_width=max(1, edge // 2), stroke_fill=(30, 10, 50))
    size = round(height * 0.44)
    while size > 10 and draw.textlength(name, font=font(size)) > width * 0.84:  # long names get smaller letters
        size -= 2
    draw.text((width / 2, height * 0.64), name, font=font(size), anchor="mm",
              fill="white", stroke_width=edge, stroke_fill=(30, 10, 50))
    return np.asarray(pill)


def sprite(rgba):
    """An RGBA picture as what blending onto I420 needs: Y, U, V planes and their alphas (0 to 256)."""
    h, w = rgba.shape[:2]
    rgb = rgba[..., :3].astype(float)
    y, u, v = yuv(rgb[..., 0], rgb[..., 1], rgb[..., 2])
    alpha = rgba[..., 3].astype(float) * (256 / 255)
    half = lambda plane: plane.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    as16 = lambda plane: np.rint(plane).astype(np.uint16)
    return [as16(y), as16(half(u)), as16(half(v))], [as16(alpha), as16(half(alpha))]


def jingle(kind):
    """About two seconds of cartoon sound for a kind of alert, as mono s16 samples at 48 kHz."""
    def tone(freq, seconds, decay):  # freq: a number or an array giving the pitch over time
        t = np.arange(int(RATE * seconds)) / RATE
        phase = 2 * np.pi * np.cumsum(np.broadcast_to(freq, t.shape)) / RATE
        return (np.sin(phase) + 0.3 * np.sin(3 * phase)) * np.exp(-t * decay)

    def whistle(start, end, seconds):  # a slide whistle with its wobble
        t = np.arange(int(RATE * seconds)) / RATE
        return tone(np.linspace(start, end, t.size) * (1 + 0.02 * np.sin(2 * np.pi * 7 * t)), seconds, 1.5)

    def boing(seconds=0.7):
        t = np.arange(int(RATE * seconds)) / RATE
        return tone(170 * (1 + 0.6 * np.exp(-t * 5) * np.sin(2 * np.pi * 9 * t)), seconds, 4)

    def xylophone(notes, each=0.12):
        return np.concatenate([tone(note, each, 14) for note in notes[:-1]] + [tone(notes[-1], 0.7, 5)])

    do, mi, sol, la, do2 = 1046.5, 1318.5, 1568.0, 1760.0, 2093.0
    parts = {
        "follow": [whistle(500, 1500, 0.45), xylophone([sol, do2])],
        "sub": [xylophone([do, mi, sol, do2]), boing()],
        "gift": [xylophone([do, mi, sol, do2], 0.09), xylophone([mi, sol, do2, do2 * 1.25], 0.09), boing(0.5)],
        "raid": [whistle(1600, 400, 0.5), boing(0.45), boing(0.45), xylophone([sol, do2])],
        "bits": [xylophone([do2, do2 * 1.25, do2 * 1.5], 0.07)],
        "present": [xylophone([sol, do2, do2 * 1.5], 0.07)],
    }[kind]
    sound = np.concatenate(parts)
    return (sound / np.abs(sound).max() * 0.3 * 32767).astype(np.int16).tobytes()


def load_sound(path):
    """A sound file as mono s16 samples at 48 kHz (at most 15 seconds)."""
    resampler, chunks = av.AudioResampler(format="s16", layout="mono", rate=RATE), []
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            chunks += [bytes(out.planes[0])[: out.samples * 2] for out in resampler.resample(frame)]
            if sum(map(len, chunks)) > RATE * 2 * 15:
                break
    return b"".join(chunks)


class Alerts:
    def __init__(self, play, folder):
        self.play, self.folder = play, folder  # play(samples): mixes a sound into the lives and the output device
        self.enabled = False
        self.lock, self.waiting, self.showing = threading.Lock(), deque(maxlen=30), None
        self.sprites = {}  # (alert number, canvas width) -> sprite

    def add(self, kind, name, detail=""):
        """Queue an alert; they are shown one after the other."""
        if self.enabled and kind in KINDS:
            title = KINDS[kind] + (f" : {detail}" if detail else "")
            self.waiting.append((time.monotonic_ns(), kind, title, str(name)[:40]))

    def _current(self):
        """The alert on screen and its age in seconds; starts the next one, with its sound, when free."""
        with self.lock:
            now = time.monotonic()
            if self.showing and now - self.showing[1] > SHOWN:
                self.showing = None
                self.sprites.clear()
            if not self.showing and self.waiting:
                self.showing = self.waiting.popleft(), now
                self.play(self._sound(self.showing[0][1]))
            return (self.showing[0], now - self.showing[1]) if self.showing else None

    def _sound(self, kind):
        for path in sorted(Path(self.folder).glob(f"{kind}.*")) if Path(self.folder).is_dir() else []:
            try:
                return load_sound(path)
            except (av.error.FFmpegError, OSError, IndexError):
                continue  # not a readable sound: fall back on the built-in jingle
        return jingle(kind)

    def draw(self, image, w, h):
        """`image` (flat I420, w x h) with the alert on screen drawn over it; `image` itself when there is none."""
        current = self._current()
        if not current:
            return image
        (number, kind, title, name), age = current
        width = even(w * (0.86 if h > w else 0.6))
        with self.lock:
            drawn = self.sprites.get((number, width))
            if drawn is None:
                drawn = self.sprites[number, width] = sprite(banner(title, name, width))
        colours, alphas = drawn
        height = colours[0].shape[0]
        # drops in from above with a bounce, fades out at the end
        t = min(age / 0.55, 1)
        drop = 1 - (1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2)  # 1 at the start, overshoots below 0, ends at 0
        top = even(h * 0.06 - drop * (height + h * 0.06))
        opacity = min(1, max(0, (SHOWN - age) / 0.4))
        left, out = even((w - width) / 2), image.copy()
        for k, plane in enumerate(planes(out, w, h)):
            s = 1 if k == 0 else 2
            y0, rows = top // s, colours[k].shape[0]
            first = max(0, -y0)  # rows still above the canvas while it drops in
            if first >= rows:
                continue
            area = plane[y0 + first : y0 + rows, left // s : left // s + colours[k].shape[1]]
            alpha = (alphas[k > 0][first:] * opacity).astype(np.uint16)
            area[...] = (colours[k][first:] * alpha + area * (256 - alpha)) >> 8
        return out


def _selfcheck():
    for kind in KINDS:
        assert RATE / 2 < len(jingle(kind)) // 2 < RATE * 4, f"{kind}: between half a second and four seconds of sound"
    colours, alphas = sprite(banner("Nouvel abonnement", "Zébulon_42", 640))
    assert colours[0].shape == alphas[0].shape == (128, 640) and colours[1].shape == (64, 320)
    assert alphas[0][64, 320] == 256 and alphas[0][0, 0] == 0, "opaque in the middle, clear in the corner"
    played, alerts = [], Alerts(lambda samples: played.append(samples), "no such folder")
    canvas = np.zeros(640 * 360 * 3 // 2, np.uint8)
    alerts.add("sub", "Zébulon_42")
    assert alerts.draw(canvas, 640, 360) is canvas, "switched off: nothing queued, nothing drawn"
    alerts.enabled = True
    alerts.add("sub", "Zébulon_42", "3 mois")
    alerts.showing = alerts.waiting.popleft(), time.monotonic() - 2  # as if it had been on screen for 2 seconds
    drawn = alerts.draw(canvas, 640, 360)
    assert drawn is not canvas and planes(drawn, 640, 360)[0][40:60].max() > 150, "banner near the top"
    assert canvas.max() == 0, "the picture it was given is left alone"


_selfcheck()
