"""CameraPro: phones as cameras -> OBS Virtual Camera, plus simultaneous live streams.

Phones open https://<pc>:8443/cam/<n> and send H.264 (and microphone PCM) over a
WebSocket. The camera that is live is decoded onto the program picture, which feeds
the virtual camera and one ffmpeg process per live destination (Twitch, Kick, ...).
The control panel is served on http://localhost:8444, reachable from this PC only.
"""
import asyncio
import contextlib
import ctypes
import datetime
import functools
import io
import ipaddress
import json
import os
import queue
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import aiohttp
import av
import cv2
import numpy as np
import pyvirtualcam
import segno
import sounddevice
from aiohttp import WSMsgType, web
from av.video.reformatter import VideoReformatter

from chat import Chat
import streamlabs
from alerts import KINDS, Alerts
from faces import Faces
from scenes import FITS, TRANSITIONS, Compositor, clean_layers, even, planes

VERSION = "1.0.10"  # also read by build.py; a release is tagged "v" + this
RELEASES = "https://api.github.com/repos/tomDeprez/CameraPro/releases/latest"
FROZEN = getattr(sys, "frozen", False)  # True in the installed program (PyInstaller), False when run from source
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))  # the pages and scripts served to browsers
# Settings and the certificate: beside the code when run from source, per user once installed
# (the program's own folder is read-only then).
DATA = Path(os.environ["APPDATA"]) / "CameraPro" if FROZEN else Path(__file__).parent
PHONE_PORT, PANEL_PORT = 8443, 8444
AUDIO_RATE = 48000  # mono s16 everywhere; the phone page captures at this rate
# shortcut: the microphone is delayed by a fixed amount to match the slower video path,
# not by a measured one; make it a setting if lips and sound drift apart.
AUDIO_DELAY_MS = 80
QUALITY = {"eco": 0.1, "standard": 0.2, "high": 0.3, "max": 0.5}  # bits per pixel per frame
SIZES = {(1280, 720), (1920, 1080), (2560, 1440), (3840, 2160), (720, 1280), (1080, 1920)}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SOCKET_BUFFER = 8 << 20  # room for a whole raw picture on the local sockets feeding ffmpeg
# A source is a phone camera or another computer's screen; each has its own capture settings.
SOURCE = {"kind": "camera", "width": 1920, "height": 1080, "fps": 30, "quality": "high", "enhance": False}
# What a new live starts with on each platform. Several lives may be on one platform (two Twitch
# accounts); "Autre" is any other RTMP server, YouTube for instance.
LIVES = {
    "Twitch": {"url": "rtmp://live.twitch.tv/app", "width": 1920, "height": 1080, "kbps": 6000},
    "Kick": {"url": "", "width": 1920, "height": 1080, "kbps": 6000},
    # mode "key": server and key typed in. "streamlabs": a live opened through Streamlabs at each start.
    "TikTok": {"url": "", "width": 1080, "height": 1920, "kbps": 4500, "mode": "key", "title": "", "category": ""},
    "Autre": {"url": "", "width": 1920, "height": 1080, "kbps": 6000},
}
MOST_LIVES = 8  # each one is a video encoder running; a laptop's graphics chip holds a handful


def new_live(number, platform, name):
    return {"id": number, "name": name, "platform": platform, "key": "", "channel": "", "fps": 30, "fit": "fill",
            **LIVES[platform]}


DEFAULTS = {
    "width": 1920, "height": 1080, "fps": 30, "audio_device": "",  # the program picture
    "cameras": [{"id": 1, **SOURCE}], "live": 1,
    # A template holds one scene (a list of layers, see scenes.py) per live; "template" is the one on air.
    "templates": [], "template": 0,
    "transition": "fade", "transition_ms": 500,  # how lives go from one template's scene to the next
    # 0: the virtual camera shows the live source. A live's id: it shows what that live sends, so
    # a program that only takes a camera (TikTok LIVE Studio) can broadcast the scenes.
    "camera_shows": 0,
    "alerts": False,  # banners and jingles for follows, subscriptions, gifts, raids and cheers
    "streams": [new_live(1, "Twitch", "Twitch"), new_live(2, "Kick", "Kick"), new_live(3, "TikTok", "TikTok")],
}


def lan_ip():
    # UDP connect sends no packet; it only asks the OS which interface routes outward.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def tls_context(ip):
    """Phones only expose the camera on HTTPS, so serve a self-signed certificate."""
    cert, key = DATA / "cert.pem", DATA / "key.pem"
    # shortcut: certificate is never renewed (825 days), delete cert.pem to regenerate.
    if not cert.exists():
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CameraPro")])
        now = datetime.datetime.now(datetime.timezone.utc)
        names = [x509.DNSName("localhost")] + [
            x509.IPAddress(ipaddress.ip_address(a)) for a in {ip, "127.0.0.1"}
        ]
        built = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(private.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(private, hashes.SHA256())
        )
        key.write_bytes(
            private.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        cert.write_bytes(built.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


def compose(frame, dw, dh, scaler):
    """Flat I420 picture of dw x dh showing `frame` whole, centred, with black bars where needed."""
    scale = min(dw / frame.width, dh / frame.height)
    w = max(2, round(frame.width * scale) // 2 * 2)
    h = max(2, round(frame.height * scale) // 2 * 2)
    return centred(scaler.reformat(frame, w, h, "yuv420p").to_ndarray().reshape(-1), w, h, dw, dh)


# One thread for OpenCV: on all cores its idle workers spin, and a 3 ms filter then costs 20 ms of processor.
cv2.setNumThreads(1)
CONTRAST = np.clip((np.arange(256) - 128) * 1.06 + 128, 0, 255).astype(np.uint8)  # 6 % more, around mid-grey
SHARPEN = np.array([[0, -0.3, 0], [-0.3, 2.2, -0.3], [0, -0.3, 0]], np.float32)  # each pixel against its 4 neighbours


def enhance(native, w, h):
    """A sharper, slightly more vivid copy of a flat I420 picture.

    Done once per decoded picture, so every output shows it; under 3 ms of processor at 1080p.
    """
    out = np.empty_like(native)
    (y, u, v), (sharp, more_u, more_v) = planes(native, w, h), planes(out, w, h)
    cv2.filter2D(y, -1, SHARPEN, dst=sharp)
    cv2.LUT(sharp, CONTRAST, dst=sharp)
    for plane, target in ((u, more_u), (v, more_v)):
        cv2.addWeighted(plane, 1.12, plane, 0, 128 * (1 - 1.12), dst=target)  # colours 12 % further from grey
    return out


def centred(image, w, h, dw, dh):
    """A w x h I420 picture in the middle of a black dw x dh one (w <= dw, h <= dh)."""
    if (w, h) == (dw, dh):
        return image
    out = np.zeros(dw * dh * 3 // 2, np.uint8)
    out[dw * dh :] = 128
    x, y = (dw - w) // 4 * 2, (dh - h) // 4 * 2
    for d, s, k in zip(planes(out, dw, dh), planes(image, w, h), (1, 2, 2)):
        d[y // k : (y + h) // k, x // k : (x + w) // k] = s
    return out


def whole(fit):
    """The scene of a live that has none: one layer, the live source, over the whole canvas."""
    return [{"source": 0, "x": 0, "y": 0, "w": 1, "h": 1, "fit": fit, "shape": "rect", "style": "none",
             "color": "#ffffff"}]


def health(fps, target, dropped=0):
    """"good", "medium" or "bad" from the delivered frame rate and the frames the sender dropped."""
    if not fps:
        return "bad"
    ratio, loss = fps / target, dropped / (fps + dropped)
    if ratio >= 0.9 and loss <= 0.02:
        return "good"
    if ratio >= 0.6 and loss <= 0.15:
        return "medium"
    return "bad"


def _selfcheck():
    tall = av.VideoFrame.from_ndarray(np.full((640, 360, 3), 255, np.uint8), "rgb24")
    scaler = VideoReformatter()
    y = planes(compose(tall, 640, 360, scaler), 640, 360)[0]
    assert y[:, :200].max() == 0 and y[:, 300:340].min() > 200, "bars on the sides, picture in the middle"
    assert planes(compose(tall, 360, 640, scaler), 360, 640)[0].min() > 200, "same shape: untouched"
    edge = np.full(64 * 64 * 3 // 2, 128, np.uint8)
    planes(edge, 64, 64)[0][:, 32:] = 160  # a soft step from 128 to 160
    better = planes(enhance(edge, 64, 64), 64, 64)
    assert better[0][5, 5] == 128 and better[1][5, 5] == 128, "flat grey stays as it is"
    assert better[0][5, 31] < 128 and better[0][5, 32] > 160, "an edge gets steeper on both sides"


_selfcheck()
assert [health(30, 30), health(29, 30, 2), health(20, 30), health(10, 30), health(0, 30)] == [
    "good", "medium", "medium", "bad", "bad"]


def new_decoder():
    ctx = av.CodecContext.create("h264", "r")
    ctx.thread_type = "SLICE"  # frame threading would add one frame of delay per thread
    ctx.options = {"flags": "low_delay"}
    return ctx


class Output:
    """The live source: its decoded picture, and that picture fitted onto the virtual camera."""

    cam, error = None, ""  # no camera: error says why, in the panel's words

    def __init__(self):
        self.scaler = VideoReformatter()  # one per thread that scales: they are not thread-safe
        self.lock = threading.RLock()  # the camera is written by the decoding thread or by the program clock
        self.scene = False  # True: the program clock draws a live's scene on the camera, feed() only decodes

    def open(self, w, h, fps):
        # shortcut: the old camera is closed before the new one is known to open (the
        # driver allows a single producer), so a failure here leaves no camera until restart.
        with self.lock:
            if self.cam:
                self.cam.close()
            # Without the camera (its driver is not installed, or OBS itself is sending to it) the rest
            # still works: sources, scenes and lives never go through it.
            try:
                self.cam, self.error = pyvirtualcam.Camera(w, h, fps, fmt=pyvirtualcam.PixelFormat.I420, backend="obs"), ""
            except RuntimeError as error:
                self.cam = None
                # the shortcut is made by install.ps1, which cannot register the driver itself (no admin rights)
                missing = "non installée" + (" : menu Démarrer, « CameraPro, caméra virtuelle »" if FROZEN else "")
                self.error = missing if "not found" in str(error) else "occupée par un autre logiciel (OBS ?)"
            self.w, self.h, self.fps = w, h, fps
            self.black = np.zeros(w * h * 3 // 2, np.uint8)
            self.black[w * h :] = 128
            self.blank()

    def show(self, image):
        with self.lock:
            if len(image) == len(self.black):  # a picture drawn for the size the camera had a moment ago is dropped
                self.frame = image, self.w, self.h  # one tuple, so readers never see a size mismatch
                if self.cam:
                    self.cam.send(image)

    def blank(self):
        self.source = None
        self.show(self.black)

    def feed(self, phone, data, improve=False):
        """Decodes for the live source and shows it. Returns the frames shown; 0 asks for a keyframe."""
        shown = phone.decode(data, improve)
        if shown:
            frame, native = phone.picture
            self.source = frame.width, frame.height
            if not self.scene:
                self.show(native if self.source == (self.w, self.h) else compose(frame, self.w, self.h, self.scaler))
        return shown


class Pcm:
    """Bounded FIFO of microphone samples, primed with a fixed delay (see AUDIO_DELAY_MS)."""

    def __init__(self):
        self.lock, self.data = threading.Lock(), bytearray()
        self.delay = AUDIO_RATE * AUDIO_DELAY_MS // 1000 * 2

    def push(self, pcm):
        with self.lock:
            if not self.data:
                self.data += bytes(self.delay)
            self.data += pcm
            late = len(self.data) - self.delay
            if late > AUDIO_RATE // 2:  # 250 ms behind (clock drift, stall): jump back to live
                del self.data[: late & ~1]

    def pull(self, size):
        with self.lock:
            chunk = bytes(self.data[:size])
            del self.data[:size]
        return chunk + bytes(size - len(chunk))


class Audio:
    """Sound of the sources on air, mixed: played on an output device and sent to the lives."""

    def __init__(self):
        self.feeds = {}  # source id -> (buffer for the output device, buffer for the lives)
        self.sounds, self.sounds_lock = [], threading.Lock()  # one-shot sounds being played, see play()
        self.stream, self.device, self.error, self.peak = None, "", "", 0.0

    def play(self, samples):
        """Mixes a finished sound (an alert's jingle) into both outputs, from its start."""
        with self.sounds_lock:
            self.sounds.append((samples, time.monotonic(), {}))

    def mixed(self, which, size):
        total = np.zeros(size // 2, np.int32)
        for buffers in list(self.feeds.values()):
            total += np.frombuffer(buffers[which].pull(size), np.int16)
        with self.sounds_lock:
            # an output that is not running never reads its part: sounds are dropped by age instead
            now = time.monotonic()
            self.sounds = [s for s in self.sounds if now - s[1] < len(s[0]) / (AUDIO_RATE * 2) + 5]
            for samples, _, taken in self.sounds:  # taken: {output: bytes it has already played}
                at = taken.get(which, 0)
                taken[which] = at + size
                chunk = np.frombuffer(samples[at : at + size], np.int16)
                total[: len(chunk)] += chunk
        return np.clip(total, -32768, 32767).astype(np.int16).tobytes()

    @staticmethod
    def outputs():
        wasapi = [i for i, api in enumerate(sounddevice.query_hostapis()) if "WASAPI" in api["name"]]
        return [d for d in sounddevice.query_devices()
                if d["hostapi"] in wasapi and d["max_output_channels"] > 0]

    def open(self, name):
        if self.stream:
            self.stream.close()
        self.stream, self.device, self.error = None, name, ""
        if not name:
            return
        try:
            index = next(d["index"] for d in self.outputs() if d["name"] == name)
            self.stream = sounddevice.RawOutputStream(
                samplerate=AUDIO_RATE, channels=1, dtype="int16", device=index, latency="low",
                callback=self._fill, extra_settings=sounddevice.WasapiSettings(auto_convert=True))
            self.stream.start()
        except StopIteration:
            self.error = f"Sortie audio introuvable : {name}"
        except sounddevice.PortAudioError as error:
            self.stream, self.error = None, str(error)

    def _fill(self, out, frames, when, status):
        out[:] = self.mixed(0, len(out))

    def feed(self, cam, pcm):
        pcm = pcm[: len(pcm) & ~1]
        if not pcm:
            return
        self.peak = max(self.peak, float(np.abs(np.frombuffer(pcm, np.int16).astype(np.int32)).max()) / 32768)
        play, program = self.feeds.setdefault(cam, (Pcm(), Pcm()))
        if self.stream:
            play.push(pcm)
        program.push(pcm)

    def level(self):
        peak, self.peak = self.peak, 0.0
        return round(peak, 3)


@functools.lru_cache
def pick_encoder():
    """Hardware H.264 encoder if one really works on this machine, else x264."""
    for name in ("h264_qsv", "h264_nvenc", "h264_amf"):
        probe = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc2=size=1280x720:rate=30", "-frames:v", "5", "-c:v", name, "-f", "null", "-"],
            stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW)
        if probe.returncode == 0:
            return name
    return "libx264"


def stream_command(conf, size, clock, encoder, picture_port, sound_port):
    w, h, fps, kbps = conf["width"], conf["height"], conf["fps"], conf["kbps"]
    # ffmpeg frames the source to this live's format: it scales on several cores, outside Python.
    filters = [] if size == (w, h) else [
        f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}" if conf["fit"] == "fill"
        else f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"]
    filters += [f"fps={fps}"] if fps != clock else []
    return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-stats_period", "1",
        # Raw source pictures and raw sound, each on a local socket.
        # Not stdin: a Windows pipe moves 4 KB at a time, far too slow for 90 MB/s of pictures.
        "-f", "rawvideo", "-pix_fmt", "yuv420p", "-video_size", f"{size[0]}x{size[1]}",
        "-framerate", str(clock), "-i", f"tcp://127.0.0.1:{picture_port}?recv_buffer_size={SOCKET_BUFFER}",
        "-f", "s16le", "-ar", str(AUDIO_RATE), "-ac", "1", "-i", f"tcp://127.0.0.1:{sound_port}",
        *(["-vf", ",".join(filters)] if filters else []),
        "-c:v", encoder, *(["-preset", "veryfast"] if encoder == "libx264" else []),
        "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k", "-g", str(fps * 2),
        "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000",
        "-f", "flv", "-flvflags", "no_duration_filesize", conf["url"].rstrip("/") + "/" + conf["key"],
    ]


class Stream:
    """One live destination: an ffmpeg child frames the source to its format, encodes and sends it."""

    def __init__(self, conf, size, fps, encoder, composed, overlay):
        # composed: this live has scenes, so its pictures are drawn here at its own format.
        # Otherwise size is the live source's own picture size when the live starts: its pixels
        # reach ffmpeg untouched and ffmpeg frames them. fps: rate of the program clock.
        self.conf, self.size, self.fps, self.composed = dict(conf), size, fps, composed
        self.overlay = overlay  # overlay(picture, w, h): draws the alert on screen over a composed picture
        self.state, self.error, self.last_error = "starting", "", ""
        self.stats, self.dropped = {"sent_fps": 0, "sent_kbps": 0}, 0
        # Two feeds with a thread each: ffmpeg reads them independently, so one thread writing
        # both would deadlock. One second of backlog each, beyond that frames are skipped.
        self.video, self.audio = queue.Queue(maxsize=fps), queue.Queue(maxsize=fps)
        doors = [socket.create_server(("127.0.0.1", 0)) for _ in range(2)]  # ffmpeg connects to these
        self.proc = subprocess.Popen(
            stream_command(conf, size, fps, encoder, *(door.getsockname()[1] for door in doors)),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        self.errors = threading.Thread(target=self._errors, daemon=True)
        for job in (self.errors, threading.Thread(target=self._progress, daemon=True),
                    threading.Thread(target=self._feed, args=(doors[0], self.video, self._framer()), daemon=True),
                    threading.Thread(target=self._feed, args=(doors[1], self.audio, bytes), daemon=True)):
            job.start()

    @property
    def active(self):
        return self.state in ("starting", "live")

    def push(self, program, pcm):
        """Called once per program frame, from the program thread only.

        program: (this live's scene or None, {source id: picture}, id of the live source).

        ffmpeg timestamps both feeds by counting what it receives, so a picture and its
        slice of sound are queued together or skipped together: that keeps them in sync.
        """
        if self.video.full() or self.audio.full():
            self.dropped += self.state == "live"  # frames skipped while ffmpeg connects are not losses
        else:
            self.video.put_nowait(program)
            self.audio.put_nowait(pcm)

    def stop(self):
        self.state = "stopped"
        threading.Timer(3, self.proc.kill).start()  # ffmpeg normally exits by itself once its feeds close

    def _framer(self):
        """Queued program state -> the bytes ffmpeg expects, in the feeding thread."""
        w, h = self.size
        scaler, shown, image = VideoReformatter(), None, None
        black = np.zeros(w * h * 3 // 2, np.uint8)
        black[w * h :] = 128
        compositor = Compositor(w, h) if self.composed else None
        # the scene used when the template on air has none for this live: the live source, whole canvas
        default = whole(self.conf["fit"])

        def framed(program):
            nonlocal shown, image
            layers, pictures, live, scene, change, faces = program
            if compositor:
                if not layers:
                    default[0]["source"], layers = live, default
                return self.overlay(compositor.render(layers, pictures, scene, change, faces), w, h)
            picture = pictures.get(live)
            if picture is None:
                return black
            frame, native = picture
            if (frame.width, frame.height) == (w, h):
                return native  # the usual case: no work here at all
            # shortcut: a source that changed shape mid-live (phone rotated, other source) is
            # fitted with bars into the shape the live started with; restart the live to re-frame it.
            if frame is not shown:
                shown, image = frame, compose(frame, w, h, scaler)
            return image

        return framed

    def _feed(self, door, feed, encode):
        """Waits for ffmpeg to connect to `door`, then sends it every item queued on `feed`."""
        door.settimeout(0.5)
        link = None
        try:
            while self.active and link is None:
                with contextlib.suppress(TimeoutError):
                    link = door.accept()[0]
            if link:
                link.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SOCKET_BUFFER)
            while self.active:
                try:
                    link.sendall(encode(feed.get(timeout=0.5)))
                except queue.Empty:
                    continue
        except (OSError, ValueError, av.error.FFmpegError):
            pass  # ffmpeg went away; _progress reports why
        finally:
            door.close()
            if link:
                link.close()

    def _errors(self):
        for raw in self.proc.stderr:
            line = raw.decode(errors="replace").strip().replace(self.conf["key"], "***")
            if line:
                self.last_error = line

    def _progress(self):
        def number(value):
            return int(value) if value and value.isdigit() else 0

        block, frames, size, at = {}, 0, 0, time.monotonic()
        for raw in self.proc.stdout:
            key, _, value = raw.decode(errors="replace").strip().partition("=")
            block[key] = value
            if key != "progress":
                continue
            now, sent, total = time.monotonic(), number(block.get("frame")), number(block.get("total_size"))
            if now > at:
                self.stats = {"sent_fps": round((sent - frames) / (now - at), 1),
                              "sent_kbps": round((total - size) * 8 / (now - at) / 1000)}
            frames, size, at = sent, total, now
            if sent and self.state == "starting":
                self.state = "live"
        code = self.proc.wait()
        self.errors.join(timeout=1)
        if self.state != "stopped":
            # ffmpeg's last line is often just "I/O error": say what that means for a live.
            detail = self.last_error or f"ffmpeg s'est arrêté (code {code})."
            self.state, self.error = "error", ("La plateforme a refusé ou coupé la connexion : vérifiez l'adresse du "
                                               f"serveur et la clé de stream. ({detail})")


class Phone:
    """One connected source (a phone, or another computer's screen)."""

    def __init__(self, ws, remote):
        self.ws, self.remote, self.ctx = ws, remote, new_decoder()
        self.frames = self.bytes = self.dropped = 0
        self.stats, self.mic, self.asked = {"fps": 0, "mbit": 0, "dropped": 0}, False, 0.0
        self.picture = None  # (latest decoded frame, its own I420 pixels)
        self.scaler = VideoReformatter()
        self.pool = ThreadPoolExecutor(max_workers=1)  # decodes this source when it is on air but not the live one

    def decode(self, data, improve=False):
        """Returns the number of frames decoded; 0 means the decoder needs a keyframe.

        improve: the source's "improve the picture" setting.
        """
        try:
            frames = self.ctx.decode(av.Packet(data))
        except av.error.FFmpegError:
            return 0
        for frame in frames:
            w, h = frame.width, frame.height
            native = compose(frame, w, h, self.scaler)  # same size: just the pixels
            if improve and not (w % 2 or h % 2):
                native = enhance(native, w, h)
                frame = av.VideoFrame.from_ndarray(native.reshape(h * 3 // 2, w), "yuv420p")  # what the scenes scale from
            self.picture = frame, native
        return len(frames)


class Studio:
    def __init__(self):
        DATA.mkdir(parents=True, exist_ok=True)
        self.path = DATA / "settings.json"
        self.update = None  # {"version", "url"} once a newer release is known
        self.clock = 0  # ticks the program clock managed in the last second; below the frame rate, the PC is overloaded
        self.signing_in = None  # the verifier of a Streamlabs sign-in in progress
        self.opened = {}  # live id -> id of the TikTok live Streamlabs opened for it, to end it with
        self.quit = asyncio.Event()
        saved = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        self.settings = {**json.loads(json.dumps(DEFAULTS)), **saved}
        for conf in self.settings["streams"]:  # lives saved before a live had a platform were named after it
            conf.setdefault("platform", conf["name"] if conf["name"] in LIVES else "Autre")
        self.pool = ThreadPoolExecutor(max_workers=1)  # everything touching the decoder and the camera
        self.phones, self.streams = {}, {}
        self.output, self.audio, self.chat = Output(), Audio(), Chat()
        self.output.open(self.settings["width"], self.settings["height"], self.settings["fps"])
        self.audio.open(self.settings["audio_device"])
        self.faces = Faces(self)
        self.alerts = Alerts(self.audio.play, DATA / "sounds")
        self.alerts.enabled = self.settings["alerts"]
        self.chat.on_event = self.celebrate

    def celebrate(self, platform, kind, name, detail=""):
        """A follow, subscription, gift, raid or cheer: listed in the chat and, when alerts are on, shown on the lives."""
        self.chat.add(platform, name, KINDS[kind] + (f" : {detail}" if detail else ""))
        self.alerts.add(kind, name, detail)

    @property
    def ip(self):
        # Asked each time, not once at start: plug the cable in later and the links and QR codes
        # move to the cable's address, instead of keeping the sources on Wi-Fi.
        return lan_ip()

    def save(self):
        self.path.write_text(json.dumps(self.settings, indent=2), "utf-8")

    def stream_conf(self, request):
        wanted = int(request.match_info["id"])
        for conf in self.settings["streams"]:
            if conf["id"] == wanted:
                return conf
        raise web.HTTPNotFound()

    def camera(self, cam):
        return next((c for c in self.settings["cameras"] if c["id"] == cam), None)

    def template(self):
        """The template on air, or None."""
        return next((t for t in self.settings["templates"] if t["id"] == self.settings["template"]), None)

    def focus_sources(self):
        """Sources whose faces must be found: those shown by something set to follow the faces."""
        template, s = self.template(), self.settings
        scenes = template["scenes"] if template else {}
        wanted = {layer["source"] for layers in scenes.values() for layer in layers if layer["fit"] == "faces"}
        # a live without a scene shows the live source, framed the way its own setting says
        if any(conf["fit"] == "faces" and not scenes.get(str(conf["id"])) for conf in s["streams"]):
            wanted.add(s["live"])
        return wanted

    def on_air(self):
        """Sources that must send pictures: the live one and those placed in the scenes on air."""
        template = self.template()
        used = {layer["source"] for layers in template["scenes"].values() for layer in layers} if template else set()
        return used | {self.settings["live"]}

    async def configure(self):
        """Tell every connected source what to capture and whether it is on air."""
        on_air = self.on_air()
        for cam, phone in list(self.phones.items()):
            c = self.camera(cam)
            if not c:
                continue
            bitrate = min(80e6, c["width"] * c["height"] * c["fps"] * QUALITY[c["quality"]])
            with contextlib.suppress(ConnectionError):
                await phone.ws.send_json({"type": "config", "kind": c["kind"], "width": c["width"],
                                          "height": c["height"], "fps": c["fps"], "bitrate": bitrate,
                                          "live": cam in on_air})

    def state(self, after=None):
        """Everything the panel shows; chat messages numbered above `after` only when it is given."""
        s, out, on_air = self.settings, self.output, self.on_air()
        cameras = []
        for c in s["cameras"]:
            phone, live = self.phones.get(c["id"]), c["id"] in on_air
            entry = {**c, "url": f"https://{self.ip}:{PHONE_PORT}/cam/{c['id']}",
                     "connected": bool(phone), "live": c["id"] == s["live"], "on_air": live}
            if phone:
                seen, target = phone.stats["fps"], c["fps"]
                if c["kind"] == "screen":  # a still screen sends few frames: judge it on losses only
                    seen = target = max(seen, 1)
                entry |= {"sent_fps": phone.stats["fps"], "mbit": phone.stats["mbit"],
                          "dropped": phone.stats["dropped"], "mic": phone.mic,
                          "health": health(seen, target, phone.stats["dropped"]) if live else ""}
            cameras.append(entry)
        streams = []
        for conf in s["streams"]:
            run = self.streams.get(conf["id"])
            entry = {**conf, "state": "idle"}
            if run:
                entry |= {"state": run.state, "error": run.error, **run.stats, "dropped": run.dropped,
                          "composed": run.composed,
                          "health": health(run.stats["sent_fps"], run.conf["fps"]) if run.state == "live" else ""}
            streams.append(entry)
        return {
            "settings": {k: s[k] for k in ("width", "height", "fps", "audio_device", "transition", "transition_ms",
                                           "camera_shows", "alerts")},
            "source": out.source, "camera_error": out.error, "cameras": cameras, "streams": streams,
            "templates": s["templates"], "template": s["template"],
            "version": VERSION, "update": self.update,
            "streamlabs": bool(s.get("streamlabs_token")),  # signed in; the token itself never leaves the server
            "clock": self.clock,
            "audio": {"devices": [d["name"] for d in self.audio.outputs()], "level": self.audio.level(),
                      "error": self.audio.error},
            "chat": {"messages": [] if after is None else self.chat.since(after), "sources": self.chat.summary()},
        }


STUDIO = web.AppKey("studio", Studio)


def program(studio):
    """Clock of the outputs: per tick, one program frame and its slice of sound for each running
    live, and the virtual camera's picture when it is set to show a live's scene."""
    due, painter, default, shown = time.perf_counter(), None, whole("fill"), None
    ticks, second = 0, time.perf_counter()
    while True:
        s, out = studio.settings, studio.output
        fps = out.fps
        due += 1 / fps
        wait = due - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        elif wait < -1:
            due = time.perf_counter()  # a second behind (the PC slept): start again from now
        # Otherwise a late tick is followed at once by the next ones. ffmpeg dates pictures by
        # counting them, so a live must get exactly `fps` of them a second: every tick given up
        # puts its clock behind real time, and viewers see the picture freeze, then jump.
        ticks += 1
        if time.perf_counter() - second >= 1:
            studio.clock, ticks, second = ticks, 0, time.perf_counter()
        live = [stream for stream in list(studio.streams.values()) if stream.active]
        on_camera = next((c for c in s["streams"] if c["id"] == s["camera_shows"]), None)
        out.scene = bool(on_camera)
        if not live and not on_camera:
            continue
        template = studio.template()
        pictures = {cam: phone.picture for cam, phone in list(studio.phones.items()) if phone.picture}
        change = s["transition"], round(s["transition_ms"] * fps / 1000)
        faces = dict(studio.faces.boxes)
        if live:
            pcm = studio.audio.mixed(1, AUDIO_RATE // fps * 2)
            for stream in live:
                scene = template["scenes"].get(str(stream.conf["id"])) if template else None
                stream.push((scene, pictures, s["live"], s["template"], change, faces), pcm)
        if on_camera:
            # The live's picture keeps its own shape on the camera: centred, with bars if the shapes differ.
            shrink = min(out.w / on_camera["width"], out.h / on_camera["height"])
            w, h = even(on_camera["width"] * shrink), even(on_camera["height"] * shrink)
            if painter is None or (painter.w, painter.h) != (w, h):
                painter = Compositor(w, h)
            layers = template["scenes"].get(str(on_camera["id"])) if template else None
            if not layers:
                default[0]["source"], default[0]["fit"], layers = s["live"], on_camera["fit"], default
            image = painter.render(layers, pictures, s["template"], change, faces)
            image = studio.alerts.draw(image, w, h)
            if image is not shown:  # a scene that stands still is sent once
                shown = image
                out.show(centred(image, w, h, out.w, out.h))


# ---- phones (HTTPS, LAN) ----

async def phone_page(request):
    if not request.app[STUDIO].camera(int(request.match_info["cam"])):
        raise web.HTTPNotFound(text="Cette source n'existe plus.")
    return web.FileResponse(HERE / "index.html", headers={"Cache-Control": "no-store"})


async def phone_socket(request):
    studio, cam = request.app[STUDIO], int(request.match_info["cam"])
    if not studio.camera(cam):
        raise web.HTTPNotFound()
    ws = web.WebSocketResponse(max_msg_size=16 << 20)
    await ws.prepare(request)
    phone, previous = Phone(ws, request.remote), studio.phones.get(cam)
    studio.phones[cam] = phone
    if previous:
        await previous.ws.close()  # one phone per camera, the newest wins
    await studio.configure()
    loop = asyncio.get_running_loop()
    try:
        async for message in ws:
            if message.type == WSMsgType.TEXT:
                report = json.loads(message.data)
                wanted, c = report.get("set"), studio.camera(cam)
                if isinstance(wanted, dict):  # the frame rate picked on the phone itself; the panel shows it too
                    if c and wanted.get("fps") in (30, 60):
                        c["fps"] = wanted["fps"]
                        studio.save()
                        await studio.configure()
                    continue
                phone.dropped += int(report.get("dropped", 0))
                phone.mic = bool(report.get("mic"))
            elif message.type == WSMsgType.BINARY and message.data and cam in studio.on_air():
                kind, body = message.data[0], message.data[1:]
                if kind == 1:
                    studio.audio.feed(cam, body)
                    continue
                phone.frames += 1
                phone.bytes += len(body)
                # One worker thread per job: frames stay ordered, and a slow decode back-pressures
                # the socket so the source drops frames instead of piling up latency. The live
                # source also feeds the virtual camera, which only studio.pool may touch.
                improve = bool((studio.camera(cam) or {}).get("enhance"))
                if cam == studio.settings["live"]:
                    shown = await loop.run_in_executor(studio.pool, studio.output.feed, phone, body, improve)
                else:
                    shown = await loop.run_in_executor(phone.pool, phone.decode, body, improve)
                if not shown and loop.time() - phone.asked > 1:
                    phone.asked = loop.time()
                    await ws.send_json({"type": "key"})  # phones only send keyframes on request
    finally:
        phone.pool.shutdown(wait=False)
        if studio.phones.get(cam) is phone:
            del studio.phones[cam]
            studio.audio.feeds.pop(cam, None)
            if cam == studio.settings["live"]:
                await loop.run_in_executor(studio.pool, studio.output.blank)
    return ws


# ---- control panel (HTTP, this PC only) ----

@web.middleware
async def local_only(request, handler):
    # The panel can start a stream to any server, so only its own page may call it:
    # this blocks other websites open in the browser (CSRF, DNS rebinding).
    allowed = {f"localhost:{PANEL_PORT}", f"127.0.0.1:{PANEL_PORT}"}
    origin = request.headers.get("Origin")
    # One exception: Streamlabs' sign-in page handing its code back, while a sign-in is in progress.
    # The code is useless without the verifier kept here, so another site gains nothing by sending one.
    handing_back = request.path == "/" and "code" in request.query and request.app[STUDIO].signing_in
    if request.host not in allowed or (origin and origin.split("//")[-1] not in allowed and not handing_back):
        raise web.HTTPForbidden()
    return await handler(request)


def reply(studio):
    return web.json_response(studio.state())


async def panel_page(request):
    studio = request.app[STUDIO]
    if "code" in request.query and studio.signing_in:  # the browser is back from Streamlabs' sign-in page
        verifier, studio.signing_in = studio.signing_in, None
        try:
            studio.settings["streamlabs_token"] = await streamlabs.token(studio.chat.session, verifier, request.query["code"])
            studio.save()
            outcome = "ok"
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError):
            outcome = "refused"
        raise web.HTTPFound(f"/?streamlabs={outcome}")  # drops the code from the address bar
    return web.FileResponse(HERE / "panel.html", headers={"Cache-Control": "no-store"})


async def streamlabs_login(request):
    """Starts a sign-in: the panel opens the address returned, and Streamlabs sends the browser back to `/`."""
    studio = request.app[STUDIO]
    studio.signing_in, code_challenge = streamlabs.challenge()
    return web.json_response({"url": streamlabs.login_url(code_challenge, PANEL_PORT)})


async def streamlabs_logout(request):
    studio = request.app[STUDIO]
    studio.settings.pop("streamlabs_token", None)
    studio.save()
    return reply(studio)


async def get_state(request):
    after = request.query.get("after", "0")
    return web.json_response(request.app[STUDIO].state(int(after) if after.isdigit() else 0))


async def set_settings(request):
    studio, body = request.app[STUDIO], await request.json()
    s = studio.settings
    picture = tuple(int(body.get(k, s[k])) for k in ("width", "height", "fps"))
    if picture != (s["width"], s["height"], s["fps"]):
        if picture[:2] not in SIZES or picture[2] not in (30, 60):
            raise web.HTTPBadRequest(text="Format d'image non pris en charge.")
        if any(stream.active for stream in studio.streams.values()):
            raise web.HTTPConflict(text="Arrêtez les diffusions avant de changer l'image.")
        s["width"], s["height"], s["fps"] = picture
        await asyncio.get_running_loop().run_in_executor(studio.pool, studio.output.open, *picture)
    if isinstance(body.get("alerts"), bool):
        s["alerts"] = studio.alerts.enabled = body["alerts"]
    if body.get("camera_shows") in [0] + [conf["id"] for conf in s["streams"]]:
        s["camera_shows"] = body["camera_shows"]
    if body.get("transition") in TRANSITIONS:
        s["transition"] = body["transition"]
    if isinstance(body.get("transition_ms"), int):
        s["transition_ms"] = min(max(body["transition_ms"], 100), 2000)
    if "audio_device" in body:
        s["audio_device"] = str(body["audio_device"])
        studio.audio.open(s["audio_device"])
    studio.save()
    await studio.configure()
    return reply(studio)


async def add_camera(request):
    studio = request.app[STUDIO]
    cameras = studio.settings["cameras"]
    cameras.append({"id": max((c["id"] for c in cameras), default=0) + 1, **SOURCE})
    studio.save()
    return reply(studio)


async def set_camera(request):
    studio, body = request.app[STUDIO], await request.json()
    c = studio.camera(int(request.match_info["id"]))
    if not c:
        raise web.HTTPNotFound()
    try:
        size, fps = (int(body.get("width", c["width"])), int(body.get("height", c["height"]))), int(body.get("fps", c["fps"]))
    except (TypeError, ValueError):
        raise web.HTTPBadRequest(text="Définition et images par seconde doivent être des nombres.")
    kind, quality = body.get("kind", c["kind"]), body.get("quality", c["quality"])
    if size not in SIZES or fps not in (30, 60) or kind not in ("camera", "screen") or quality not in QUALITY:
        raise web.HTTPBadRequest(text="Réglage de source non pris en charge.")
    c |= {"kind": kind, "width": size[0], "height": size[1], "fps": fps, "quality": quality,
          "enhance": body["enhance"] if isinstance(body.get("enhance"), bool) else bool(c.get("enhance"))}
    studio.save()
    await studio.configure()
    return reply(studio)


async def remove_camera(request):
    studio, cam = request.app[STUDIO], int(request.match_info["id"])
    s = studio.settings
    c = studio.camera(cam)
    if c:
        s["cameras"].remove(c)
        phone = studio.phones.pop(cam, None)
        if phone:
            await phone.ws.close()
        if s["live"] == cam:
            await go_live(studio, s["cameras"][0]["id"] if s["cameras"] else 0)
        studio.save()
    return reply(studio)


async def go_live(studio, cam):
    studio.settings["live"] = cam
    if cam in studio.phones:
        studio.phones[cam].ctx = new_decoder()  # the phone answers "live" with a keyframe
    await asyncio.get_running_loop().run_in_executor(studio.pool, studio.output.blank)
    await studio.configure()


async def set_live(request):
    studio, cam = request.app[STUDIO], int(request.match_info["id"])
    if not studio.camera(cam):
        raise web.HTTPNotFound()
    await go_live(studio, cam)
    studio.save()
    return reply(studio)


async def qr_code(request):
    studio = request.app[STUDIO]
    out = io.BytesIO()
    segno.make(f"https://{studio.ip}:{PHONE_PORT}/cam/{int(request.match_info['id'])}").save(
        out, kind="svg", scale=4, border=2)
    return web.Response(body=out.getvalue(), content_type="image/svg+xml")


PREVIEW_SIDE = 1280  # longer side of the pictures shown on the panel's monitor
_jpegs = {}  # slot -> (picture, its JPEG): several viewers of one picture share a single encode


def jpeg(slot, image, w, h, side=PREVIEW_SIDE):
    """JPEG of a flat I420 picture, its longer side reduced to `side`; `slot` names what is being shown."""
    hit = _jpegs.get(slot)
    if hit and hit[0] is image:
        return hit[1]
    shrink, pixels = min(1, side / max(w, h)), image
    if shrink < 1:  # reduced plane by plane, before the colour conversion: fewer pixels to convert and to encode
        sw, sh = even(w * shrink), even(h * shrink)
        pixels = np.empty(sw * sh * 3 // 2, np.uint8)
        for big, little in zip(planes(image, w, h), planes(pixels, sw, sh)):
            cv2.resize(big, little.shape[::-1], dst=little, interpolation=cv2.INTER_AREA)
        w, h = sw, sh
    # OpenCV's encoder (libjpeg-turbo): less than half the processor time of ffmpeg's for the same picture
    bgr = cv2.cvtColor(pixels.reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_I420)
    data = cv2.imencode(".jpg", bgr, (cv2.IMWRITE_JPEG_QUALITY, 88))[1].tobytes()
    _jpegs[slot] = image, data
    return data


async def preview(request):
    """MJPEG for the panel's monitor.

    ?source=1: the live source's own picture, in its own shape. ?stream=<id>: what that live
    sends. Otherwise: the virtual camera.
    """
    studio, loop, seen = request.app[STUDIO], asyncio.get_running_loop(), None
    conf = next((c for c in studio.settings["streams"] if str(c["id"]) == request.query.get("stream")), None)
    response = web.StreamResponse(headers={
        "Content-Type": "multipart/x-mixed-replace; boundary=frame", "Cache-Control": "no-store"})
    await response.prepare(request)
    if conf:
        # The live's own picture (its scene in the template on air, transitions included), drawn
        # here at reduced size: it shows what the live sends, or would send, whether it runs or not.
        shrink = min(1, PREVIEW_SIDE / max(conf["width"], conf["height"]))
        w, h = even(conf["width"] * shrink), even(conf["height"] * shrink)
        compositor = Compositor(w, h)
        default = whole(conf["fit"])
    # Each viewer of a live draws it with its own compositor, so its pictures get their own slot.
    slot = f"stream {id(request)}" if conf else None
    try:
        while True:
            s = studio.settings
            if conf:
                template = studio.template()
                layers = template["scenes"].get(str(conf["id"])) if template else None
                if not layers:
                    default[0]["source"], layers = s["live"], default
                pictures = {cam: phone.picture for cam, phone in list(studio.phones.items()) if phone.picture}
                change = s["transition"], round(s["transition_ms"] / 50)  # this loop runs 20 times a second
                image = await loop.run_in_executor(None, compositor.render, layers, pictures, s["template"], change,
                                                   dict(studio.faces.boxes))
                current = slot, studio.alerts.draw(image, w, h), w, h
            elif "source" in request.query and s["live"] in studio.phones and studio.phones[s["live"]].picture:
                frame, native = studio.phones[s["live"]].picture
                current = "source", native, frame.width, frame.height
            else:
                current = "camera", *studio.output.frame
            if current[1] is not seen:
                seen = current[1]
                data = await loop.run_in_executor(None, jpeg, *current)
                await response.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n"
                                     % len(data) + data + b"\r\n")
            await asyncio.sleep(0.05)
    except ConnectionError:
        pass  # the panel closed or changed what it shows
    finally:
        _jpegs.pop(slot, None)
    return response


async def thumbs(request):
    """Small pictures of every connected source, for the scene editor: one byte of source id, then a JPEG."""
    studio, loop, seen = request.app[STUDIO], asyncio.get_running_loop(), {}
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    with contextlib.suppress(ConnectionError):
        while True:
            for cam, phone in list(studio.phones.items()):
                picture = phone.picture
                if picture and seen.get(cam) is not picture[0] and cam < 256:
                    seen[cam] = picture[0]
                    data = await loop.run_in_executor(
                        None, jpeg, f"thumb {cam}", picture[1], picture[0].width, picture[0].height, 640)
                    await ws.send_bytes(bytes([cam]) + data)
            try:  # doubles as the pause between rounds and as the way to notice the page left
                if (await ws.receive(timeout=0.15)).type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.CLOSED):
                    break
            except asyncio.TimeoutError:
                pass
    return ws


def clean_scenes(studio, raw):
    return {str(conf["id"]): clean_layers(raw.get(str(conf["id"]), [])) for conf in studio.settings["streams"]}


async def save_template(request):
    """Creates a template (id 0) or changes one: its name, its scenes, or both."""
    studio, body, wanted = request.app[STUDIO], await request.json(), int(request.match_info["id"])
    templates = studio.settings["templates"]
    template = next((t for t in templates if t["id"] == wanted), None)
    if wanted and not template:
        raise web.HTTPNotFound()
    try:
        scenes = clean_scenes(studio, body["scenes"]) if "scenes" in body else None
    except (AttributeError, KeyError, TypeError, ValueError):
        raise web.HTTPBadRequest(text="Scène illisible.")
    if not template:
        if len(templates) >= 30:
            raise web.HTTPBadRequest(text="30 templates au maximum.")
        template = {"id": max((t["id"] for t in templates), default=0) + 1, "name": "",
                    "scenes": clean_scenes(studio, {})}
        templates.append(template)
    if scenes is not None:
        template["scenes"] = scenes
    template["name"] = str(body.get("name", template["name"])).strip()[:40] or f"Template {template['id']}"
    studio.save()
    await studio.configure()  # the sources placed in the scenes on air may have changed
    return reply(studio)


async def remove_template(request):
    studio, wanted = request.app[STUDIO], int(request.match_info["id"])
    s = studio.settings
    s["templates"] = [t for t in s["templates"] if t["id"] != wanted]
    if s["template"] == wanted:
        s["template"] = 0
    studio.save()
    await studio.configure()
    return reply(studio)


async def air_template(request):
    """Puts a template on air (0: none, every live shows the live source)."""
    studio, wanted = request.app[STUDIO], int(request.match_info["id"])
    if wanted and not any(t["id"] == wanted for t in studio.settings["templates"]):
        raise web.HTTPNotFound()
    studio.settings["template"] = wanted
    studio.save()
    await studio.configure()
    return reply(studio)


async def panel_file(request):
    return web.FileResponse(HERE / request.match_info["name"], headers={"Cache-Control": "no-store"})


async def add_stream(request):
    """One more live: another account, or another platform."""
    studio, platform = request.app[STUDIO], (await request.json()).get("platform")
    streams = studio.settings["streams"]
    if platform not in LIVES:
        raise web.HTTPBadRequest(text="Plateforme inconnue.")
    if len(streams) >= MOST_LIVES:
        raise web.HTTPBadRequest(text=f"{MOST_LIVES} lives au maximum.")
    same = sum(conf["platform"] == platform for conf in streams)
    streams.append(new_live(max((conf["id"] for conf in streams), default=0) + 1, platform,
                            f"{platform} {same + 1}" if same else platform))
    studio.save()
    return reply(studio)


async def remove_stream(request):
    studio = request.app[STUDIO]
    conf = studio.stream_conf(request)
    run = studio.streams.get(conf["id"])
    if run and run.active:
        raise web.HTTPConflict(text="Arrêtez ce live avant de le retirer.")
    s = studio.settings
    s["streams"].remove(conf)
    studio.streams.pop(conf["id"], None)
    for template in s["templates"]:  # its scenes go with it
        template["scenes"].pop(str(conf["id"]), None)
    if s["camera_shows"] == conf["id"]:
        s["camera_shows"] = 0
    studio.save()
    studio.chat.follow(s["streams"])
    return reply(studio)


async def set_stream(request):
    studio, body = request.app[STUDIO], await request.json()
    conf = studio.stream_conf(request)
    run = studio.streams.get(conf["id"])
    if run and run.active:
        # A running live keeps the format and server it started with. Its chat channel is
        # separate from the picture, so that one may still be set.
        if any(str(body[k]).strip() != str(conf[k]) for k in ("url", "key", "width", "height", "fps", "kbps", "fit")
               if k in body):
            raise web.HTTPConflict(text="Arrêtez ce live avant de changer son format, son serveur ou sa clé.")
        conf["channel"] = str(body.get("channel", conf["channel"])).strip().lstrip("@").lower()
        studio.save()
        studio.chat.follow(studio.settings["streams"])
        return reply(studio)
    url = str(body.get("url", conf["url"])).strip()
    if url and not url.startswith(("rtmp://", "rtmps://")):
        raise web.HTTPBadRequest(text="L'URL du serveur doit commencer par rtmp:// ou rtmps://")
    # A stream key pasted here would be sent as a host name to the DNS: refuse anything that is not a server.
    host = url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]
    if url and "." not in host and host != "localhost":
        raise web.HTTPBadRequest(text="Ce champ attend l'adresse du serveur (pour Twitch : rtmp://live.twitch.tv/app), "
                                      "pas la clé. Collez la clé dans « Clé de stream ».")
    try:
        width, height, fps, kbps = (int(body.get(k, conf[k])) for k in ("width", "height", "fps", "kbps"))
    except (TypeError, ValueError):
        raise web.HTTPBadRequest(text="Largeur, hauteur et débit doivent être des nombres.")
    if not (160 <= width <= 3840 and 160 <= height <= 3840) or width % 2 or height % 2:
        raise web.HTTPBadRequest(text="Largeur et hauteur : nombres pairs entre 160 et 3840.")
    if fps not in (30, 60) or not 300 <= kbps <= 40000:
        raise web.HTTPBadRequest(text="Débit entre 300 et 40000 kbit/s, 30 ou 60 images par seconde.")
    channel = str(body.get("channel", conf["channel"])).strip().lstrip("@").lower()
    conf["name"] = str(body.get("name", conf["name"])).strip()[:30] or conf["name"]
    if body.get("mode") in ("key", "streamlabs"):
        conf["mode"] = body["mode"]
    for field, longest in (("title", 100), ("category", 50)):
        if field in body:
            conf[field] = str(body[field]).strip()[:longest]
    conf |= {"url": url, "key": str(body.get("key", conf["key"])).strip(), "channel": channel,
             "width": width, "height": height,
             "fps": fps, "kbps": kbps, "fit": body["fit"] if body.get("fit") in FITS else conf["fit"]}
    studio.save()
    studio.chat.follow(studio.settings["streams"])
    return reply(studio)


async def start_stream(request):
    studio = request.app[STUDIO]
    conf = studio.stream_conf(request)
    through_streamlabs = conf.get("mode") == "streamlabs"
    access = studio.settings.get("streamlabs_token")
    if through_streamlabs and not access:
        raise web.HTTPBadRequest(text="Connectez-vous d'abord à Streamlabs avec votre compte TikTok (Réglages du live).")
    if not through_streamlabs and (not conf["url"] or not conf["key"]):
        raise web.HTTPBadRequest(text="Renseignez l'URL du serveur et la clé de diffusion.")
    if not shutil.which("ffmpeg"):
        raise web.HTTPBadRequest(text="ffmpeg est introuvable : installez-le (winget install Gyan.FFmpeg).")
    previous = studio.streams.pop(conf["id"], None)
    if previous:
        previous.stop()
    await close_opened(studio, conf["id"])
    if through_streamlabs:  # Streamlabs opens the TikTok live and says where to send it; nothing of it is saved
        try:
            url, key, studio.opened[conf["id"]] = await streamlabs.start(
                studio.chat.session, access, conf.get("title") or "Live", conf.get("category", ""))
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise web.HTTPBadRequest(text=f"Streamlabs n'a pas ouvert le live TikTok. Sa réponse : {error}")
        conf = {**conf, "url": url, "key": key}
    encoder = await asyncio.get_running_loop().run_in_executor(None, pick_encoder)
    out = studio.output
    # A live with a scene in any template is drawn here at its own format, so templates can be
    # swapped while it runs; a live without scenes takes the cheaper path (ffmpeg frames it).
    # Following faces and drawing alerts are done here too, so they also need this path.
    composed = (conf["fit"] == "faces" or studio.settings["alerts"]
                or any(t["scenes"].get(str(conf["id"])) for t in studio.settings["templates"]))
    size = (conf["width"], conf["height"]) if composed else out.source or (out.w, out.h)
    studio.streams[conf["id"]] = Stream(conf, size, out.fps, encoder, composed, studio.alerts.draw)
    return reply(studio)


async def close_opened(studio, stream_id):
    """Ends the TikTok live Streamlabs opened for a live, if there is one: else TikTok keeps it open, without picture."""
    opened, access = studio.opened.pop(stream_id, None), studio.settings.get("streamlabs_token")
    if opened and access:
        with contextlib.suppress(aiohttp.ClientError, asyncio.TimeoutError):
            await streamlabs.end(studio.chat.session, access, opened)


async def stop_stream(request):
    studio = request.app[STUDIO]
    stream_id = studio.stream_conf(request)["id"]
    run = studio.streams.pop(stream_id, None)
    if run:
        run.stop()
    await close_opened(studio, stream_id)
    return reply(studio)


async def phone_stats(app):
    studio = app[STUDIO]

    async def every_second():
        while True:
            await asyncio.sleep(1)
            for phone in list(studio.phones.values()):
                phone.stats = {"fps": phone.frames, "mbit": round(phone.bytes * 8 / 1e6, 1),
                               "dropped": phone.dropped}
                phone.frames = phone.bytes = phone.dropped = 0

    task = asyncio.create_task(every_second())
    yield
    task.cancel()


def newer(candidate, current):
    """True if version "1.2.10" is above "1.2.9"; raises ValueError on anything that is not numbers and dots."""
    return [int(part) for part in candidate.split(".")] > [int(part) for part in current.split(".")]


assert newer("1.0.1", "1.0.0") and newer("1.10.0", "1.9.9") and not newer("1.0.0", "1.0.0") and not newer("0.9", "1.0.0")


async def find_update(studio):
    """Asks GitHub for the latest release; the panel says so when it is newer than this copy."""
    try:
        async with studio.chat.session.get(RELEASES, timeout=aiohttp.ClientTimeout(total=10),
                                           headers={"Accept": "application/vnd.github+json"}) as response:
            release = await response.json()
        latest = release["tag_name"].lstrip("v")
        if newer(latest, VERSION):
            # the page that gives the install command: run again, it updates without a security warning
            studio.update = {"version": latest, "url": "https://github.com/tomDeprez/CameraPro#installer"}
    except (aiohttp.ClientError, asyncio.TimeoutError, AttributeError, KeyError, TypeError, ValueError):
        pass  # offline, or no release yet: nothing to offer


async def test_alert(request):
    """Plays an alert as if it had just happened, to see and hear it."""
    kind = (await request.json()).get("kind")
    if kind not in KINDS:
        raise web.HTTPBadRequest(text="Type d'alerte inconnu.")
    studio = request.app[STUDIO]
    if not studio.alerts.enabled:
        raise web.HTTPConflict(text="Activez d'abord les alertes.")
    studio.celebrate("Test", kind, "VotrePseudo", {"sub": "3 mois", "gift": "5 abonnements", "raid": "42 viewers",
                                                   "bits": "100 bits"}.get(kind, ""))
    return reply(studio)


async def quit_app(request):
    request.app[STUDIO].quit.set()
    return web.json_response({})


async def serve():
    if sys.platform == "win32":
        # Above normal priority: decoding must not stutter while a video call loads the CPU.
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x8000)

    studio = Studio()
    studio.chat.follow(studio.settings["streams"])
    threading.Thread(target=program, args=(studio,), daemon=True).start()

    phones = web.Application()
    phones.add_routes([web.get(r"/cam/{cam:\d+}", phone_page), web.get(r"/cam/{cam:\d+}/ws", phone_socket)])
    panel = web.Application(middlewares=[local_only])
    panel.cleanup_ctx.append(phone_stats)
    panel.add_routes([
        web.get("/", panel_page), web.get("/api/state", get_state), web.get("/preview", preview),
        web.get(r"/qr/{id:\d+}.svg", qr_code), web.post("/api/settings", set_settings),
        web.post("/api/cameras", add_camera), web.delete(r"/api/cameras/{id:\d+}", remove_camera),
        web.post(r"/api/cameras/{id:\d+}", set_camera),
        web.post(r"/api/cameras/{id:\d+}/live", set_live), web.post(r"/api/streams/{id:\d+}", set_stream),
        web.post("/api/streams", add_stream), web.delete(r"/api/streams/{id:\d+}", remove_stream),
        web.post(r"/api/streams/{id:\d+}/start", start_stream),
        web.post(r"/api/streams/{id:\d+}/stop", stop_stream),
        web.get(r"/{name:editor\.(?:js|css)}", panel_file), web.get("/api/thumbs", thumbs),
        web.post(r"/api/templates/{id:\d+}", save_template), web.delete(r"/api/templates/{id:\d+}", remove_template),
        web.post(r"/api/templates/{id:\d+}/air", air_template), web.post("/api/quit", quit_app),
        web.post("/api/alerts/test", test_alert),
        web.post("/api/streamlabs/login", streamlabs_login), web.post("/api/streamlabs/logout", streamlabs_logout),
    ])
    for app, host, port, tls in ((phones, "0.0.0.0", PHONE_PORT, tls_context(studio.ip)),
                                 (panel, "127.0.0.1", PANEL_PORT, None)):
        app[STUDIO] = studio
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, host, port, ssl_context=tls).start()

    print(f"Camera virtuelle : {studio.output.cam.device if studio.output.cam else studio.output.error}")
    print(f"Regie            : http://localhost:{PANEL_PORT}")
    for c in studio.settings["cameras"]:
        print(f"Source {c['id']}         : https://{studio.ip}:{PHONE_PORT}/cam/{c['id']}")
    print("Ctrl+C pour arreter.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://localhost:{PANEL_PORT}")
    # Only the installed program looks for updates: a copy run from source is updated with git.
    checking = asyncio.create_task(find_update(studio)) if FROZEN or "--check-updates" in sys.argv else None
    try:
        await studio.quit.wait()
    finally:
        if checking:
            checking.cancel()
        for stream in studio.streams.values():
            stream.stop()
        for stream_id in list(studio.opened):
            await close_opened(studio, stream_id)
        if studio.output.cam:
            studio.output.cam.close()


def main():
    panel = f"http://127.0.0.1:{PANEL_PORT}"
    try:  # already running (the installed program has no window): just show its panel again
        urllib.request.urlopen(f"{panel}/api/state", timeout=1).close()
        webbrowser.open(panel.replace("127.0.0.1", "localhost"))
        return
    except (urllib.error.URLError, OSError):
        pass
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    except Exception as error:
        if not FROZEN:
            raise
        # No console in the installed program: say why it cannot start.
        ctypes.windll.user32.MessageBoxW(None, f"{type(error).__name__} : {error}", "CameraPro", 0x10)


if __name__ == "__main__":
    main()
