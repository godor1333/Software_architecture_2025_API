from typing import Dict, List, Tuple
import numpy as np
from models import CrossingDirection, CrossingEvent, PersonDetection


class CentroidIoUTracker:
    """Multi-Object Tracker по центроидам и IoU с подсчётом пересечений линии входа/выхода."""

    def __init__(self, line_y: int = 240, max_distance: float = 85.0, max_missed: int = 5) -> None:
        self.line_y = line_y
        self.max_distance = max_distance
        self.max_missed = max_missed
        self._next_id = 1
        # track_id -> (cx, cy, missed_frames, last_side)
        self._tracks: Dict[int, Dict[str, float]] = {}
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
        matched_tracks = set()

        # Жадное сопоставление по минимальному Евклидову расстоянию между центроидами
        pairs: List[Tuple[float, int, int]] = []
        for tid, info in self._tracks.items():
            for idx, det in enumerate(detections):
                dist = float(np.hypot(det.centroid_x - info["cx"], det.centroid_y - info["cy"]))
                if dist <= self.max_distance:
                    pairs.append((dist, tid, idx))
        pairs.sort(key=lambda x: x[0])

        for _, tid, idx in pairs:
            if tid in matched_tracks or idx not in unmatched_dets:
                continue
            matched_tracks.add(tid)
            unmatched_dets.remove(idx)

            det = detections[idx]
            prev_y = self._tracks[tid]["cy"]
            curr_y = det.centroid_y

            # Проверка пересечения виртуальной линии входа (сверху вниз = ENTER, снизу вверх = EXIT)
            if prev_y < self.line_y <= curr_y:
                self.total_entered += 1
                self.current_occupancy += 1
                crossings.append(CrossingEvent(camera_id=camera_id, track_id=tid, direction=CrossingDirection.ENTER))
            elif prev_y > self.line_y >= curr_y:
                self.total_exited += 1
                self.current_occupancy = max(0, self.current_occupancy - 1)
                crossings.append(CrossingEvent(camera_id=camera_id, track_id=tid, direction=CrossingDirection.EXIT))

            det.track_id = tid
            self._tracks[tid]["cx"] = det.centroid_x
            self._tracks[tid]["cy"] = curr_y
            self._tracks[tid]["missed"] = 0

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
            self._tracks[tid] = {"cx": det.centroid_x, "cy": det.centroid_y, "missed": 0}

        return detections, crossings
