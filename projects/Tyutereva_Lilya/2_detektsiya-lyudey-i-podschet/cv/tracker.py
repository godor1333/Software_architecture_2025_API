from collections import deque
from typing import Deque, Dict, List, Set, Tuple
import numpy as np
from models import CrossingDirection, CrossingEvent, PersonDetection


def _bbox_iou(a: PersonDetection, b: Tuple[int, int, int, int]) -> float:
    x1 = max(a.x_min, b[0])
    y1 = max(a.y_min, b[1])
    x2 = min(a.x_max, b[2])
    y2 = min(a.y_max, b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    area_a = max(1, (a.x_max - a.x_min) * (a.y_max - a.y_min))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(area_a + area_b - inter)


class IoUCentroidTracker:
    """Multi-Object Tracker (ByteTrack-style IoU + расстояние центроидов + гистерезис линии входа)."""

    def __init__(
        self,
        line_y: int = 215,
        max_distance: float = 110.0,
        min_iou: float = 0.12,
        max_missed: int = 8,
        min_hits: int = 2,
    ) -> None:
        self.line_y = line_y
        self.max_distance = max_distance
        self.min_iou = min_iou
        self.max_missed = max_missed
        self.min_hits = min_hits
        self._next_id = 1
        self._tracks: Dict[int, Dict] = {}
        self.trajectories: Dict[int, Deque[Tuple[int, int]]] = {}
        self._counted_enter: Set[int] = set()
        self._counted_exit: Set[int] = set()
        self.total_entered = 0
        self.total_exited = 0
        self.current_occupancy = 0

    def update(self, detections: List[PersonDetection], camera_id: str) -> Tuple[List[PersonDetection], List[CrossingEvent]]:
        crossings: List[CrossingEvent] = []
        if not detections:
            for tid in list(self._tracks.keys()):
                self._tracks[tid]["missed"] += 1
                if self._tracks[tid]["missed"] > self.max_missed:
                    del self._tracks[tid]
            return [], crossings

        unmatched_dets = set(range(len(detections)))
        matched_tracks: Set[int] = set()

        # Стоимость пары (чем меньше, тем лучше): комбинируем (1 - IoU) и нормированное расстояние
        candidates: List[Tuple[float, int, int]] = []
        for tid, info in self._tracks.items():
            for idx, det in enumerate(detections):
                iou = _bbox_iou(det, info["bbox"])
                dist = float(np.hypot(det.centroid_x - info["cx"], det.centroid_y - info["cy"]))
                if iou >= self.min_iou or dist <= self.max_distance:
                    cost = (1.0 - iou) * 0.65 + (dist / max(1.0, self.max_distance)) * 0.35
                    candidates.append((cost, tid, idx))
        candidates.sort(key=lambda x: x[0])

        for _, tid, idx in candidates:
            if tid in matched_tracks or idx not in unmatched_dets:
                continue
            matched_tracks.add(tid)
            unmatched_dets.remove(idx)

            det = detections[idx]
            info = self._tracks[tid]
            prev_y = info["anchor_y"]
            # Используем нижнюю опорную точку (ноги/центр нижней трети) — стандарт для подсчёта прохода
            curr_y = det.y_min + 0.72 * (det.y_max - det.y_min)
            info["hits"] += 1

            # Подсчёт пересечения линии после подтверждения стабильного трека (min_hits)
            if info["hits"] >= self.min_hits:
                if prev_y >= self.line_y > curr_y and tid not in self._counted_enter:
                    self._counted_enter.add(tid)
                    self.total_entered += 1
                    self.current_occupancy += 1
                    crossings.append(CrossingEvent(camera_id=camera_id, track_id=tid, direction=CrossingDirection.ENTER))
                elif prev_y <= self.line_y < curr_y and tid not in self._counted_exit:
                    self._counted_exit.add(tid)
                    self.total_exited += 1
                    self.current_occupancy = max(0, self.current_occupancy - 1)
                    crossings.append(CrossingEvent(camera_id=camera_id, track_id=tid, direction=CrossingDirection.EXIT))

            det.track_id = tid
            info["cx"] = det.centroid_x
            info["cy"] = det.centroid_y
            info["anchor_y"] = curr_y
            info["bbox"] = (det.x_min, det.y_min, det.x_max, det.y_max)
            info["missed"] = 0
            self.trajectories[tid].append((int(det.centroid_x), int(curr_y)))

        for tid in list(self._tracks.keys()):
            if tid not in matched_tracks:
                self._tracks[tid]["missed"] += 1
                if self._tracks[tid]["missed"] > self.max_missed:
                    del self._tracks[tid]

        for idx in sorted(unmatched_dets):
            det = detections[idx]
            tid = self._next_id
            self._next_id += 1
            det.track_id = tid
            anchor_y = det.y_min + 0.72 * (det.y_max - det.y_min)
            self._tracks[tid] = {
                "cx": det.centroid_x,
                "cy": det.centroid_y,
                "anchor_y": anchor_y,
                "bbox": (det.x_min, det.y_min, det.x_max, det.y_max),
                "missed": 0,
                "hits": 1,
            }
            self.trajectories[tid] = deque([(int(det.centroid_x), int(anchor_y))], maxlen=25)

        return detections, crossings

    def get_trajectories_dict(self) -> Dict[int, List[Tuple[int, int]]]:
        return {tid: list(pts) for tid, pts in self.trajectories.items()}
