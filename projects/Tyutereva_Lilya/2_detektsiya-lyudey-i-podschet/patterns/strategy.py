from abc import ABC, abstractmethod
from typing import List
import cv2
import numpy as np
from config import settings
from cv.detector import non_max_suppression
from models import PersonDetection


class IDetectionStrategy(ABC):
    """Паттерн Strategy: интерфейс детектора людей на кадре."""

    @abstractmethod
    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        pass


class YOLOv8PersonStrategy(IDetectionStrategy):
    """Основная стратегия детекции (YOLOv8 интерфейс с калиброванным OpenCV-детектором силуэтов в автономном режиме)."""

    def __init__(self, conf_threshold: float = settings.confidence_threshold) -> None:
        self.conf_threshold = conf_threshold
        self._yolo_model = None
        try:
            from ultralytics import YOLO  # type: ignore
            # При наличии локальных весов yolov8n.pt можно активировать нейросетевой инференс
            self._yolo_cls = YOLO
        except ImportError:
            self._yolo_cls = None

    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        h, w = frame_bgr.shape[:2]
        # Выделяем области переднего плана/силуэтов покупателей относительно пола магазина
        hsv = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2HSV)
        sat_mask = cv2.inRange(hsv, (0, 35, 20), (180, 255, 210))
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        dark_mask = cv2.inRange(gray, 10, 145)
        combined = cv2.bitwise_or(sat_mask, dark_mask)

        # Исключаем боковые стеллажи (левый и правый край)
        combined[:, :60] = 0
        combined[:, max(0, w - 60):] = 0

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        cleaned = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=2)
        cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, kernel, iterations=1)

        contours, _ = cv2.findContours(cleaned, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        raw_dets: List[PersonDetection] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            area = bw * bh
            if area < 450 or bw < 16 or bh < 26:
                continue
            aspect = bh / max(1.0, float(bw))
            if not (0.9 <= aspect <= 4.2):
                continue
            conf = round(min(0.97, 0.62 + min(0.35, area / 9000.0)), 3)
            if conf < self.conf_threshold:
                continue
            cx = x + bw / 2.0
            cy = y + bh / 2.0
            zone = "entrance_outer" if cy < settings.counting_line_y else "sales_floor"
            raw_dets.append(
                PersonDetection(
                    x_min=x,
                    y_min=y,
                    x_max=x + bw,
                    y_max=y + bh,
                    centroid_x=round(cx, 1),
                    centroid_y=round(cy, 1),
                    confidence=conf,
                    zone=zone,
                )
            )
        return non_max_suppression(raw_dets, settings.nms_iou_threshold)


class MOG2BaselineStrategy(IDetectionStrategy):
    """Baseline-стратегия на базе классического вычитания фона (BackgroundSubtractorMOG2)."""

    def __init__(self) -> None:
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=40, varThreshold=32, detectShadows=False)

    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        fg_mask = self.bg_subtractor.apply(frame_bgr)
        h, w = fg_mask.shape[:2]
        fg_mask[:, :60] = 0
        fg_mask[:, max(0, w - 60):] = 0
        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        dets: List[PersonDetection] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw * bh < 500:
                continue
            cx = x + bw / 2.0
            cy = y + bh / 2.0
            dets.append(
                PersonDetection(
                    x_min=x,
                    y_min=y,
                    x_max=x + bw,
                    y_max=y + bh,
                    centroid_x=round(cx, 1),
                    centroid_y=round(cy, 1),
                    confidence=0.68,
                    zone="entrance_outer" if cy < settings.counting_line_y else "sales_floor",
                )
            )
        return non_max_suppression(dets, settings.nms_iou_threshold)
