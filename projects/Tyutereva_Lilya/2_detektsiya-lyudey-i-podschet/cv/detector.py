from typing import List, Tuple
import cv2
import numpy as np
from models import CrossingEvent, PersonDetection


def non_max_suppression(detections: List[PersonDetection], iou_threshold: float = 0.45) -> List[PersonDetection]:
    """Удаляет дублирующиеся пересекающиеся рамки людей (NMS)."""
    if not detections:
        return []
    boxes = np.array([[d.x_min, d.y_min, d.x_max, d.y_max] for d in detections], dtype=float)
    scores = np.array([d.confidence for d in detections], dtype=float)
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(1.0, (x2 - x1 + 1.0) * (y2 - y1 + 1.0))
    order = scores.argsort()[::-1]

    keep: List[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1 + 1.0) * np.maximum(0.0, yy2 - yy1 + 1.0)
        iou = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(iou <= iou_threshold)[0] + 1]

    return [detections[idx] for idx in keep]


def annotate_store_frame(
    frame_bgr: np.ndarray,
    detections: List[PersonDetection],
    line_y: int,
    entered: int,
    exited: int,
    occupancy: int,
    recent_crossings: List[CrossingEvent],
) -> np.ndarray:
    """Отрисовывает рамки посетителей, линию входа/выхода и статистику загрузки магазина."""
    canvas = frame_bgr.copy()
    h, w = canvas.shape[:2]

    # Линия пересечения входа/выхода
    cv2.line(canvas, (0, line_y), (w, line_y), (0, 215, 255), 2)
    cv2.putText(canvas, "ENTRANCE LINE (IN -> DOWN / OUT -> UP)", (12, max(20, line_y - 8)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 215, 255), 1, cv2.LINE_AA)

    for det in detections:
        color = (40, 220, 90)
        cv2.rectangle(canvas, (det.x_min, det.y_min), (det.x_max, det.y_max), color, 2)
        cx, cy = int(det.centroid_x), int(det.centroid_y)
        cv2.circle(canvas, (cx, cy), 4, (0, 0, 255), -1)
        tid = f"ID:{det.track_id}" if det.track_id is not None else "Person"
        label = f"{tid} ({det.confidence:.0%})"
        cv2.putText(canvas, label, (det.x_min, max(16, det.y_min - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2, cv2.LINE_AA)

    # HUD панель сверху
    cv2.rectangle(canvas, (0, 0), (w, 34), (25, 25, 35), -1)
    hud = f"IN: {entered}   OUT: {exited}   OCCUPANCY: {occupancy}   DETECTED: {len(detections)}"
    cv2.putText(canvas, hud, (12, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 2, cv2.LINE_AA)

    if recent_crossings:
        ev = recent_crossings[-1]
        cv2.putText(canvas, f"EVENT: Track #{ev.track_id} {ev.direction.value}",
                    (12, h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 255), 2, cv2.LINE_AA)
    return canvas


def synthesize_store_frame(
    people_positions: List[Tuple[int, int, int, int]],
    width: int = 640,
    height: int = 480,
    line_y: int = 240,
) -> np.ndarray:
    """Генерирует синтетический кадр с камеры магазина (пол с разметкой + силуэты покупателей)."""
    frame = np.full((height, width, 3), (225, 228, 232), dtype=np.uint8)
    # Рисуем плитку пола и стеллажи по краям
    for gx in range(0, width, 80):
        cv2.line(frame, (gx, 0), (gx, height), (205, 208, 212), 1)
    for gy in range(0, height, 80):
        cv2.line(frame, (0, gy), (width, gy), (205, 208, 212), 1)
    cv2.rectangle(frame, (0, 0), (55, height), (140, 145, 155), -1)
    cv2.rectangle(frame, (width - 55, 0), (width, height), (140, 145, 155), -1)
    cv2.line(frame, (55, line_y), (width - 55, line_y), (185, 185, 195), 2)

    for (cx, cy, bw, bh) in people_positions:
        x1 = max(60, cx - bw // 2)
        y1 = max(5, cy - bh // 2)
        x2 = min(width - 60, cx + bw // 2)
        y2 = min(height - 5, cy + bh // 2)
        # Силуэт посетителя (одежда + голова)
        cv2.rectangle(frame, (x1, y1 + bh // 4), (x2, y2), (55, 70, 120), -1)
        head_r = max(6, bw // 4)
        cv2.circle(frame, (cx, max(head_r + 2, y1 + bh // 6)), head_r, (45, 55, 90), -1)

    return frame
