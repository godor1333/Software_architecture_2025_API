from typing import Tuple
import cv2
import numpy as np


class FramePreprocessor:
    """Предобработка кадров с RTSP/MP4-камеры: приведение разрешения и нормализация освещённости (CLAHE)."""

    def __init__(self, target_size: Tuple[int, int] = (720, 404)) -> None:
        self.target_size = target_size
        self.clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8))

    def process(self, frame_bgr: np.ndarray) -> np.ndarray:
        if (frame_bgr.shape[1], frame_bgr.shape[0]) != self.target_size:
            frame_bgr = cv2.resize(frame_bgr, self.target_size, interpolation=cv2.INTER_LINEAR)
        lab = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        l_eq = self.clahe.apply(l_chan)
        merged = cv2.merge((l_eq, a_chan, b_chan))
        return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
