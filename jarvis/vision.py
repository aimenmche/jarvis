import cv2
import itertools
import os
from datetime import datetime

_counter = itertools.count()


class Camera:
    def __init__(self, camera_index=0):
        self.index = camera_index
        self.screenshot_dir = os.path.expanduser("~/Pictures/Jarvis")
        os.makedirs(self.screenshot_dir, exist_ok=True)

    def capture(self):
        cap = cv2.VideoCapture(self.index)
        try:
            if not cap.isOpened():
                return None
            ret, frame = cap.read()
            if not ret or frame is None:
                return None
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            path = os.path.join(self.screenshot_dir, f"cam_{stamp}_{next(_counter):06d}.jpg")
            if not cv2.imwrite(path, frame):
                return None
            return path
        finally:
            cap.release()
