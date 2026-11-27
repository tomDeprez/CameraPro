"""Face tracking: where the faces are in a source's picture.

Looked for five times a second on a copy 480 pixels wide (YuNet, through OpenCV), and only
in the sources that a layer set to "follow the faces" shows: it costs a few percent of a core.
"""
import sys
import threading
import time
from pathlib import Path

import av
import cv2
from av.video.reformatter import VideoReformatter

MODEL = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets" / "face_detection_yunet_2023mar.onnx"
SIDE = 480       # longer side of the copy searched: faces down to about 5 % of the picture's width are found
KEEP = 1.5       # seconds the last faces stay valid once none is found (someone looks down, a hand passes)


def find(frame, scaler, detectors):
    """The box around every face of an av.VideoFrame as (x0, y0, x1, y1) fractions, or None."""
    shrink = SIDE / max(frame.width, frame.height)
    w, h = int(frame.width * shrink) // 2 * 2, int(frame.height * shrink) // 2 * 2
    image = scaler.reformat(frame, w, h, "bgr24").to_ndarray()
    detector = detectors.get((w, h))
    if detector is None:
        detector = detectors[w, h] = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), 0.7, 0.3, 20)
    found = detector.detect(image)[1]
    if found is None:
        return None
    clip = lambda value: min(max(float(value), 0.0), 1.0)
    return (clip(min(f[0] for f in found) / w), clip(min(f[1] for f in found) / h),
            clip(max(f[0] + f[2] for f in found) / w), clip(max(f[1] + f[3] for f in found) / h))


class Faces:
    def __init__(self, studio):
        self.studio = studio
        self.boxes = {}  # source id -> box around its faces; absent when there is none
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        scaler, detectors, seen = VideoReformatter(), {}, {}
        while True:
            time.sleep(0.2)
            wanted = self.studio.focus_sources()
            for cam in [cam for cam in self.boxes if cam not in wanted]:
                del self.boxes[cam]
            for cam in wanted:
                phone = self.studio.phones.get(cam)
                if not phone or not phone.picture:
                    continue
                try:
                    box = find(phone.picture[0], scaler, detectors)
                except (cv2.error, av.error.FFmpegError):
                    continue  # one unreadable picture: keep the previous answer
                if box:
                    self.boxes[cam], seen[cam] = box, time.monotonic()
                elif time.monotonic() - seen.get(cam, 0) > KEEP:
                    self.boxes.pop(cam, None)
