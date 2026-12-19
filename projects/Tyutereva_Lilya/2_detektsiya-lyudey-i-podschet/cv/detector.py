from typing import Dict, List, Tuple
import cv2
import numpy as np
from models import CrossingEvent, PersonDetection


def non_max_suppression(detections: List[PersonDetection], iou_threshold: float = 0.45) -> List[PersonDetection]:
    """Удаляет перекрывающиеся bounding box'ы людей (NMS)."""
    if not detections:
        return []
    boxes = [[d.x_min, d.y_min, d.x_max - d.x_min, d.y_max - d.y_min] for d in detections]
    scores = [float(d.confidence) for d in detections]
    idxs = cv2.dnn.NMSBoxes(boxes, scores, 0.0, iou_threshold)
    if len(idxs) == 0:
        return []
    return [detections[int(i)] for i in np.array(idxs).flatten()]


def annotate_store_frame(
    frame_bgr: np.ndarray,
    detections: List[PersonDetection],
    line_y: int,
    entered: int,
    exited: int,
    occupancy: int,
    recent_crossings: List[CrossingEvent],
    trajectories: Dict[int, List[Tuple[int, int]]] | None = None,
) -> np.ndarray:
    """Отрисовывает bounding box'ы YOLOv8, траектории треков, линию подсчёта и статистику магазина."""
    canvas = frame_bgr.copy()
    h, w = canvas.shape[:2]

    # Виртуальная линия входа/выхода (вглубь зала = ENTER, к камере = EXIT)
    cv2.line(canvas, (0, line_y), (w, line_y), (0, 215, 255), 2)
    line_lbl = "COUNTING LINE (UP -> ENTER / DOWN -> EXIT)"
    (lw, lh), _ = cv2.getTextSize(line_lbl, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
    cv2.rectangle(canvas, (8, max(36, line_y - lh - 10)), (16 + lw, max(40, line_y - 2)), (20, 24, 34), -1)
    cv2.putText(
        canvas,
        line_lbl,
        (12, max(48, line_y - 6)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (0, 215, 255),
        1,
        cv2.LINE_AA,
    )

    for det in detections:
        color = (40, 220, 90)
        cv2.rectangle(canvas, (det.x_min, det.y_min), (det.x_max, det.y_max), color, 2)
        cx, cy = int(det.centroid_x), int(det.centroid_y)
        cv2.circle(canvas, (cx, cy), 4, (0, 60, 255), -1)

        if trajectories and det.track_id is not None and det.track_id in trajectories:
            pts = trajectories[det.track_id]
            for j in range(1, len(pts)):
                cv2.line(canvas, pts[j - 1], pts[j], (255, 180, 40), 2)

        tid = f"ID:{det.track_id}" if det.track_id is not None else "person"
        label = f"{tid} {det.confidence:.0%}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
        cv2.rectangle(canvas, (det.x_min, max(0, det.y_min - th - 8)), (det.x_min + tw + 6, det.y_min), color, -1)
        cv2.putText(
            canvas,
            label,
            (det.x_min + 3, max(th + 2, det.y_min - 4)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 0, 0),
            2,
            cv2.LINE_AA,
        )

    # Полупрозрачная HUD панель сверху
    overlay = canvas.copy()
    cv2.rectangle(overlay, (0, 0), (w, 34), (20, 24, 34), -1)
    cv2.addWeighted(overlay, 0.78, canvas, 0.22, 0, canvas)
    hud = f"YOLOv8n  |  IN: {entered}   OUT: {exited}   IN-AISLE: {occupancy}   DETECTED: {len(detections)}"
    cv2.putText(canvas, hud, (12, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)

    if recent_crossings:
        ev = recent_crossings[-1]
        cv2.putText(
            canvas,
            f"LAST EVENT: Track #{ev.track_id} {ev.direction.value}",
            (12, h - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (0, 255, 255),
            2,
            cv2.LINE_AA,
        )
    return canvas
