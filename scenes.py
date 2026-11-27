"""Scenes: several sources drawn on one live's canvas, each with a shape and an outline.

A layer places a source in a rectangle given as fractions of the canvas:
{"source": 2, "x": 0.7, "y": 0.68, "w": 0.26, "h": 0.26, "fit": "fill",
 "shape": "round", "style": "neon", "color": "#ff3d8b"}
"""
import av
import numpy as np
from av.video.reformatter import VideoReformatter

FITS = ("fill", "fit", "faces")  # cropped to cover the layer, whole with bars, or cropped around the faces
SHAPES = ("rect", "round", "circle")
STYLES = ("none", "line", "neon", "gradient", "shadow")
HOT = ((124, 92, 255), (255, 61, 139), (255, 138, 61))  # the gradient outline: violet, pink, orange
EMPTY = (36, 128, 128)  # dark grey shown where a layer's source is not connected


def planes(buf, w, h):
    """Y, U, V views of a flat I420 buffer."""
    y, c = w * h, w * h // 4
    return (
        buf[:y].reshape(h, w),
        buf[y : y + c].reshape(h // 2, w // 2),
        buf[y + c :].reshape(h // 2, w // 2),
    )


def yuv(r, g, b):
    """BT.601 studio-range Y, U, V of an RGB colour; works on numbers and on arrays."""
    return (16 + (65.738 * r + 129.057 * g + 25.064 * b) / 256,
            128 + (-37.945 * r - 74.494 * g + 112.439 * b) / 256,
            128 + (112.439 * r - 94.154 * g - 18.285 * b) / 256)


def even(value):
    return int(value) // 2 * 2


def frame_boxes(y0, y1, x0, x1, m):
    """A frame of thickness m along the inside of a rectangle, as boxes, plus the middle left over."""
    if not m:
        return [], (y0, y1, x0, x1)
    if 2 * m >= min(y1 - y0, x1 - x0):
        return [(y0, y1, x0, x1)], None
    return ([(y0, y0 + m, x0, x1), (y1 - m, y1, x0, x1), (y0 + m, y1 - m, x0, x0 + m), (y0 + m, y1 - m, x1 - m, x1)],
            (y0 + m, y1 - m, x0 + m, x1 - m))


def blend(dst, src, alpha):
    """dst = src where alpha is 256, dst where it is 0; alpha is a uint16 array."""
    dst[...] = (src * alpha + dst * (256 - alpha)) >> 8


def face_window(fw, fh, aspect, box):
    """Centre and width, in source pixels, of the window of shape `aspect` (w / h) that frames the faces.

    box: (x0, y0, x1, y1) around every face, as fractions of the picture, or None. One face is
    framed head and shoulders; several make the window as wide as it takes to hold them all,
    wider than the picture is tall if need be (the layer then shows bars above and below).
    Without a face it is the largest centred window: the same picture as "fill".
    """
    full = min(fw, fh * aspect)
    if not box:
        return fw / 2, fh / 2, full
    x0, y0, x1, y1 = box
    bw, bh = (x1 - x0) * fw, (y1 - y0) * fh
    width = max(full / 3, bw * 2.4, bh * 3 * aspect)  # never closer than 3 times "fill"
    if width > full:  # the comfortable framing does not fit: settle for holding every face
        width = max(full, min(fw, bw * 1.15))
    return (x0 + x1) / 2 * fw, (y0 + y1) / 2 * fh + bh * 0.3, width


TRANSITIONS = ("cut", "fade", "slide", "wipe", "dip")


def transition(kind, old, new, t, w, h):
    """The canvas part-way (0 < t < 1) from the `old` picture to the `new` one."""
    t = t * t * (3 - 2 * t)  # ease in and out
    if kind in ("fade", "dip"):
        if kind == "dip":  # through black: the old picture goes out, then the new one comes in
            old, new, t = (old, None, t * 2) if t < 0.5 else (None, new, t * 2 - 1)
        k = np.uint16(round(t * 256))
        out = np.empty_like(old if old is not None else new)
        for plane, (a, b) in enumerate(zip(planes(old, w, h) if old is not None else (0, 128, 128),
                                           planes(new, w, h) if new is not None else (0, 128, 128))):
            planes(out, w, h)[plane][...] = (a * (256 - k) + b * k) >> 8
        return out
    out = old.copy()
    shift = even(round(w * t))
    for o, a, b, s in zip(planes(out, w, h), planes(old, w, h), planes(new, w, h), (1, 2, 2)):
        x = shift // s
        if kind == "slide" and x:  # the new picture pushes the old one out to the left
            o[:, : o.shape[1] - x] = a[:, x:]
            o[:, o.shape[1] - x :] = b[:, :x]
        elif x:  # wipe: the new picture is uncovered from the left
            o[:, :x] = b[:, :x]
    return out


class Outline:
    """Per-pixel coverage of one layer's shape and outline, computed once for a placement.

    Only the pixels near the edges are stored: the middle of a layer is a plain copy.
    """

    def __init__(self, x, y, w, h, shape, style, color, cw, ch):
        self.spec = (x, y, w, h, shape, style, color)
        unit = max(2, even(round(min(cw, ch) * 0.006)))  # outline thickness follows the canvas size
        radius = min(w, h) / 2 if shape == "circle" else min(w, h) * 0.08 if shape == "round" else 0
        ring = unit if style in ("line", "neon", "gradient") else 0
        halo = unit * 6 if style in ("neon", "shadow") else 0
        rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))

        def distance(box, step):
            """Signed distance in pixels (negative inside) from each pixel of a box to the shape."""
            y0, y1, x0, x1 = box
            ys = (np.arange(y0, y1, step) + step / 2)[:, None]
            xs = (np.arange(x0, x1, step) + step / 2)[None, :]
            qx = np.abs(xs - (x + w / 2)) - (w / 2 - radius)
            qy = np.abs(ys - (y + h / 2)) - (h / 2 - radius)
            d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - radius
            return d, xs, ys

        def alpha(a):
            return np.rint(np.clip(a, 0, 1) * 256).astype(np.uint16)

        # The picture: only pixels near a rounded edge are partly covered.
        boxes, self.core = frame_boxes(y, y + h, x, x + w, even(radius) + 2 if radius else 0)
        self.soft = [(box, [alpha(0.5 - distance(box, step)[0]) for step in (1, 2)]) for box in boxes]

        # The outline: a ring just inside the edge, a halo fading outside it.
        self.decor = []
        if ring or halo:
            reach = even(halo + max(ring, radius)) + 2
            for y0, y1, x0, x1 in frame_boxes(y - halo, y + h + halo, x - halo, x + w + halo, reach)[0]:
                box = max(y0, 0), min(y1, ch), max(x0, 0), min(x1, cw)
                if box[0] >= box[1] or box[2] >= box[3]:
                    continue
                alphas, colors = [], []
                for step in (1, 2):
                    d, xs, ys = distance(box, step)
                    cover = np.clip(0.5 - d, 0, 1) * np.clip(d + ring + 0.5, 0, 1) if ring else 0
                    if style == "neon":
                        cover = np.maximum(cover, 0.75 * np.exp(-((np.maximum(d, 0) / (halo / 2.5)) ** 2)) * (d > 0))
                    if style == "shadow":
                        cover = 0.55 * np.exp(-((np.maximum(d, 0) / (halo / 2)) ** 2)) * (d > 0)
                    alphas.append(alpha(cover))
                    if style == "gradient":  # violet to pink to orange across the layer's diagonal
                        t = np.clip(((xs - x) / w + (ys - y) / h) / 2, 0, 1) * 2
                        first, second = np.clip(1 - t, 0, 1), np.clip(t - 1, 0, 1)
                        mixed = [HOT[0][i] * first + HOT[2][i] * second + HOT[1][i] * (1 - first - second)
                                 for i in range(3)]
                        colors.append([np.rint(c).astype(np.uint16) for c in yuv(*mixed)])
                    else:
                        colors.append([round(c) for c in yuv(*((0, 0, 0) if style == "shadow" else rgb))])
                self.decor.append((box, alphas, colors))


class Compositor:
    """Draws a scene onto one live's canvas. Not thread-safe: one per feeding thread."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.scalers, self.scaled, self.outlines = {}, {}, {}
        self.layers, self.frames, self.image = None, None, None
        self.scene, self.leaving = None, None  # leaving: (old picture, kind, step, steps) during a transition
        self.faces, self.windows = {}, {}  # windows: layer index -> (where it is heading, where it looks now)

    def render(self, layers, pictures, scene=None, change=("cut", 0), faces=None):
        """Flat I420 canvas; `pictures` maps a source id to (frame, the frame's own I420 pixels).

        scene: what identifies the scene (the template's id). When it changes, the picture goes
        from the old scene to the new one with `change`: (kind of transition, length in frames).
        faces: {source id: box around its faces}, for the layers that follow the faces.
        """
        if scene != self.scene and self.image is not None and change[0] != "cut" and change[1] > 1:
            self.leaving = self.image, change[0], 0, change[1]
        self.scene, self.faces = scene, faces or {}
        image = self._scene(layers, pictures)
        if self.leaving:
            old, kind, step, steps = self.leaving
            self.leaving = (old, kind, step + 1, steps) if step + 2 < steps else None
            return transition(kind, old, image, (step + 1) / steps, self.w, self.h)
        return image

    def _scene(self, layers, pictures):
        frames = [pictures[layer["source"]][0] if layer["source"] in pictures else None for layer in layers]
        if layers is self.layers and len(frames) == len(self.frames) and all(
                a is b for a, b in zip(frames, self.frames)) and not any(layer["fit"] == "faces" for layer in layers):
            return self.image  # nothing moved: sources that stand still cost nothing
        out = np.zeros(self.w * self.h * 3 // 2, np.uint8)
        out[self.w * self.h :] = 128
        canvas = planes(out, self.w, self.h)
        for index, layer in enumerate(layers):
            self._draw(canvas, index, layer, pictures.get(layer["source"]))
        self.layers, self.frames, self.image = layers, frames, out
        return out

    def _draw(self, canvas, index, layer, picture):
        x, y = even(round(layer["x"] * self.w)), even(round(layer["y"] * self.h))
        w = min(max(2, even(round(layer["w"] * self.w))), self.w - x)
        h = min(max(2, even(round(layer["h"] * self.h))), self.h - y)
        if w < 2 or h < 2:
            return
        spec = (x, y, w, h, layer["shape"], layer["style"], layer["color"])
        outline = self.outlines.get(index)
        if outline is None or outline.spec != spec:
            outline = self.outlines[index] = Outline(*spec, self.w, self.h)
        source = self._scaled(index, picture, w, h, layer["fit"], self.faces.get(layer["source"])) if picture else None
        for k, plane in enumerate(canvas):
            s = 1 if k == 0 else 2

            def part(box):
                y0, y1, x0, x1 = box
                dst = plane[y0 // s : y1 // s, x0 // s : x1 // s]
                src = source[k][(y0 - y) // s : (y1 - y) // s, (x0 - x) // s : (x1 - x) // s] if source else EMPTY[k]
                return dst, src

            if outline.core:
                dst, src = part(outline.core)
                dst[...] = src
            for box, alphas in outline.soft:
                blend(*part(box), alphas[k > 0])
            for (y0, y1, x0, x1), alphas, colors in outline.decor:
                blend(plane[y0 // s : y1 // s, x0 // s : x1 // s], colors[k > 0][k] if isinstance(
                    colors[k > 0][0], np.ndarray) else colors[0][k], alphas[k > 0])

    def _window(self, index, frame, w, h, box):
        """The part of the source a face-following layer shows: (x, y, width, height), gliding to the faces."""
        fw, fh = frame.width, frame.height
        target = face_window(fw, fh, w / h, box)
        goal, now = self.windows.get(index) or (target, target)
        if any(abs(a - b) > 0.04 * goal[2] for a, b in zip(target, goal)):  # smaller moves are the detector's jitter
            goal = target
        now = tuple(n + (g - n) * 0.1 for n, g in zip(now, goal))  # a tenth of the way each frame
        self.windows[index] = goal, now
        ww = max(2, even(min(now[2], fw)))
        wh = max(2, even(min(ww * h / w, fh)))  # capped by the picture's height: _scaled then adds bars
        return even(min(max(now[0] - ww / 2, 0), fw - ww)), even(min(max(now[1] - wh / 2, 0), fh - wh)), ww, wh

    def _scaled(self, index, picture, w, h, fit, box=None):
        """Y, U, V of the source scaled to a w x h layer: cropped to cover it, whole with bars, or on the faces."""
        frame, native = picture
        window = self._window(index, frame, w, h, box) if fit == "faces" else None
        cached = self.scaled.get(index)
        if cached and cached[0] is frame and cached[1] == (w, h, fit, window):
            return cached[2]
        if window:
            x, y, ww, wh = window
            pixels = np.concatenate([p[y // k : (y + wh) // k, x // k : (x + ww) // k].ravel()
                                     for p, k in zip(planes(native, frame.width, frame.height), (1, 2, 2))])
            th = min(h, even(w * wh / ww))  # shorter than the layer when the window had to go wider than "fill"
            if (ww, wh) != (w, th):
                part = av.VideoFrame.from_ndarray(pixels.reshape(wh * 3 // 2, ww), "yuv420p")
                scaler = self.scalers.setdefault(index, VideoReformatter())
                pixels = scaler.reformat(part, w, th, "yuv420p").to_ndarray().reshape(-1)
            result = planes(pixels, w, th)
            if th < h:
                bars = np.zeros(w * h * 3 // 2, np.uint8)
                bars[w * h :] = 128
                top = even((h - th) / 2)
                for d, p, k in zip(planes(bars, w, h), result, (1, 2, 2)):
                    d[top // k : (top + th) // k] = p
                result = planes(bars, w, h)
            self.scaled[index] = frame, (w, h, fit, window), result
            return result
        scale = (max if fit == "fill" else min)(w / frame.width, h / frame.height)
        sw, sh = max(2, even(round(frame.width * scale))), max(2, even(round(frame.height * scale)))
        if fit == "fill":
            sw, sh = max(sw, w), max(sh, h)
        if (sw, sh) == (frame.width, frame.height):
            pixels = native
        else:
            scaler = self.scalers.setdefault(index, VideoReformatter())
            pixels = scaler.reformat(frame, sw, sh, "yuv420p").to_ndarray().reshape(-1)
        source = planes(pixels, sw, sh)
        cw, ch = min(sw, w), min(sh, h)  # the part in common, centred in both
        sx, sy, dx, dy = even((sw - cw) / 2), even((sh - ch) / 2), even((w - cw) / 2), even((h - ch) / 2)
        if (cw, ch) == (w, h):
            result = [p[sy // k : (sy + h) // k, sx // k : (sx + w) // k] for p, k in zip(source, (1, 2, 2))]
        else:  # "fit": bars inside the layer
            bars = np.zeros(w * h * 3 // 2, np.uint8)
            bars[w * h :] = 128
            result = planes(bars, w, h)
            for d, p, k in zip(result, source, (1, 2, 2)):
                d[dy // k : (dy + ch) // k, dx // k : (dx + cw) // k] = p[sy // k : (sy + ch) // k, sx // k : (sx + cw) // k]
        self.scaled[index] = frame, (w, h, fit, window), result
        return result


def clean_layers(raw):
    """Layers received from the panel, validated; raises ValueError or TypeError on nonsense."""
    layers = []
    for item in list(raw)[:8]:
        w, h = min(max(float(item["w"]), 0.05), 1), min(max(float(item["h"]), 0.05), 1)
        color = str(item.get("color", "#ffffff")).lower()
        if len(color) != 7 or color[0] != "#" or any(c not in "0123456789abcdef" for c in color[1:]):
            color = "#ffffff"
        layers.append({
            "source": int(item["source"]),
            "x": round(min(max(float(item["x"]), 0), 1 - w), 4), "y": round(min(max(float(item["y"]), 0), 1 - h), 4),
            "w": round(w, 4), "h": round(h, 4),
            "fit": item.get("fit") if item.get("fit") in FITS else "fill",
            "shape": item.get("shape") if item.get("shape") in SHAPES else "rect",
            "style": item.get("style") if item.get("style") in STYLES else "none",
            "color": color,
        })
    return layers


def _selfcheck():
    import av

    white = av.VideoFrame.from_ndarray(np.full((360, 640, 3), 255, np.uint8), "rgb24").reformat(format="yuv420p")
    pictures = {1: (white, white.to_ndarray().reshape(-1))}
    scene = clean_layers([{"source": 1, "x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5, "shape": "circle", "style": "line",
                           "color": "#FF0000"}, {"source": 7, "x": 0, "y": 0, "w": 0.1, "h": 0.1}])
    y, u, v = planes(Compositor(640, 360).render(scene, pictures), 640, 360)
    assert y[180, 320] > 200, "picture in the middle of the circle"
    assert y[92, 162] == 0, "corner of the layer's box is outside the circle: canvas shows through"
    assert v[90, 80] > 200, "red ring on the shape's left edge"
    assert y[10, 10] == EMPTY[0], "a layer whose source is missing is a grey box"
    assert face_window(1920, 1080, 16 / 9, None) == (960, 540, 1920), "no face: the whole picture"
    one = face_window(1920, 1080, 16 / 9, (0.45, 0.4, 0.55, 0.6))
    assert 640 <= one[2] < 1920 and abs(one[0] - 960) < 1, "one face: zoomed in, centred on it"
    assert face_window(1920, 1080, 16 / 9, (0.1, 0.4, 0.9, 0.6))[2] == 1920, "faces far apart: pulled back to hold both"
    assert face_window(1920, 1080, 9 / 16, (0.1, 0.4, 0.9, 0.6))[2] > 1080 * 9 / 16, "vertical layer: wider than fill"
    dark, bright = np.zeros(8 * 4 * 3 // 2, np.uint8), np.full(8 * 4 * 3 // 2, 200, np.uint8)
    assert 90 < planes(transition("fade", dark, bright, 0.5, 8, 4), 8, 4)[0][0, 0] < 110, "half-way through a fade"
    half = planes(transition("wipe", dark, bright, 0.5, 8, 4), 8, 4)[0]
    assert half[0, 0] == 200 and half[0, 7] == 0, "wipe: new picture on the left, old one still on the right"
    assert planes(transition("dip", bright, bright, 0.5, 8, 4), 8, 4)[0].max() == 0, "dip: black in the middle"


_selfcheck()
