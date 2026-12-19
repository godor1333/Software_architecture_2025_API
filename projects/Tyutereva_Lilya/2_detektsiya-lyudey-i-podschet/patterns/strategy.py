from abc import ABC, abstractmethod
import os
from typing import List
import cv2
import numpy as np
import onnxruntime as ort
from config import settings
from cv.detector import non_max_suppression
from models import PersonDetection


class IDetectionStrategy(ABC):
    """Паттерн Strategy: интерфейс детектора людей на кадре."""

    @abstractmethod
    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        pass


class YOLOv8OnnxStrategy(IDetectionStrategy):
    """Нейросетевая детекция людей на базе предобученной YOLOv8n (COCO class 0: person, ONNX Runtime)."""

    def __init__(
        self,
        model_path: str = settings.yolo_onnx_path,
        conf_threshold: float = settings.confidence_threshold,
        iou_threshold: float = settings.nms_iou_threshold,
    ) -> None:
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"YOLOv8 ONNX weights not found: {model_path}")
        self.conf_threshold = conf_threshold
        self.iou_threshold = iou_threshold
        self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    def _classify_zone(self, cx: float, cy: float, width: int) -> str:
        aisle = "left_aisle" if cx < width * 0.45 else "right_aisle"
        depth = "far_zone" if cy < settings.counting_line_y else "near_zone"
        return f"{aisle}:{depth}"

    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        h, w = frame_bgr.shape[:2]
        scale = min(640.0 / w, 640.0 / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(frame_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)

        canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
        dx, dy = (640 - nw) // 2, (640 - nh) // 2
        canvas[dy : dy + nh, dx : dx + nw] = resized

        blob = canvas[:, :, ::-1].transpose(2, 0, 1).astype(np.float32) / 255.0
        outputs = self.session.run(None, {self.input_name: blob[None, ...]})
        pred = outputs[0][0]
        if pred.shape[0] == 84:
            pred = pred.T  # (8400, 84)

        # COCO class index 0 -> column 4 corresponds to 'person'
        person_scores = pred[:, 4]
        mask = person_scores >= self.conf_threshold
        if not np.any(mask):
            return []

        boxes = pred[mask, :4]
        scores = person_scores[mask]

        x1 = np.clip((boxes[:, 0] - boxes[:, 2] / 2.0 - dx) / scale, 0, w - 1)
        y1 = np.clip((boxes[:, 1] - boxes[:, 3] / 2.0 - dy) / scale, 0, h - 1)
        x2 = np.clip((boxes[:, 0] + boxes[:, 2] / 2.0 - dx) / scale, 0, w - 1)
        y2 = np.clip((boxes[:, 1] + boxes[:, 3] / 2.0 - dy) / scale, 0, h - 1)

        raw_dets: List[PersonDetection] = []
        for i in range(len(scores)):
            ix1, iy1, ix2, iy2 = int(x1[i]), int(y1[i]), int(x2[i]), int(y2[i])
            if ix2 - ix1 < 12 or iy2 - iy1 < 20:
                continue
            cx = (ix1 + ix2) / 2.0
            cy = (iy1 + iy2) / 2.0
            raw_dets.append(
                PersonDetection(
                    x_min=ix1,
                    y_min=iy1,
                    x_max=ix2,
                    y_max=iy2,
                    centroid_x=round(cx, 1),
                    centroid_y=round(cy, 1),
                    confidence=round(float(scores[i]), 3),
                    zone=self._classify_zone(cx, cy, w),
                )
            )
        return non_max_suppression(raw_dets, self.iou_threshold)


class MOG2BaselineStrategy(IDetectionStrategy):
    """Классический baseline-метод вычитания фона (BackgroundSubtractorMOG2 + морфология)."""

    def __init__(self) -> None:
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(
            history=60, varThreshold=40, detectShadows=True
        )
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    def detect(self, frame_bgr: np.ndarray) -> List[PersonDetection]:
        h, w = frame_bgr.shape[:2]
        fg_mask = self.bg_subtractor.apply(frame_bgr)
        _, fg_mask = cv2.threshold(fg_mask, 200, 255, cv2.THRESH_BINARY)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, self.kernel, iterations=1)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, self.kernel, iterations=2)

        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        dets: List[PersonDetection] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw * bh < 1400 or bh < 45:
                continue
            cx = x + bw / 2.0
            cy = y + bh / 2.0
            aisle = "left_aisle" if cx < w * 0.45 else "right_aisle"
            depth = "far_zone" if cy < settings.counting_line_y else "near_zone"
            dets.append(
                PersonDetection(
                    x_min=x,
                    y_min=y,
                    x_max=x + bw,
                    y_max=y + bh,
                    centroid_x=round(cx, 1),
                    centroid_y=round(cy, 1),
                    confidence=0.60,
                    zone=f"{aisle}:{depth}",
                )
            )
        return non_max_suppression(dets, settings.nms_iou_threshold)
