from typing import Tuple
import cv2
import numpy as np


class FramePreprocessor:
    """Предобработка кадров с RTSP-камер: изменение размера и CLAHE-нормализация."""

    def __init__(self, target_size: Tuple[int, int] = (640, 480)) -> None:
        self.target_size = target_size
        self.clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

    def process(self, frame_bgr: np.ndarray) -> np.ndarray:
        resized = cv2.resize(frame_bgr, self.target_size, interpolation=cv2.INTER_LINEAR)
        lab = cv2.cvtColor(resized, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        l_eq = self.clahe.apply(l_chan)
        merged = cv2.merge((l_eq, a_chan, b_chan))
        return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
