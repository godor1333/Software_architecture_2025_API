import json
import os
import time
from typing import Dict, List, Tuple
import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from config import settings
from cv.detector import annotate_store_frame, synthesize_store_frame
from cv.preprocessor import FramePreprocessor
from cv.tracker import CentroidIoUTracker
from patterns.strategy import MOG2BaselineStrategy, YOLOv8PersonStrategy


def _compute_iou(box_a: Tuple[int, int, int, int], box_b: Tuple[int, int, int, int]) -> float:
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    area_a = max(1, (box_a[2] - box_a[0]) * (box_a[3] - box_a[1]))
    area_b = max(1, (box_b[2] - box_b[0]) * (box_b[3] - box_b[1]))
    return inter / float(area_a + area_b - inter)


def _evaluate_strategy(strategy_name: str, strategy, frames_and_gt) -> Dict:
    preprocessor = FramePreprocessor((settings.frame_width, settings.frame_height))
    tracker = CentroidIoUTracker(line_y=settings.counting_line_y)
    tp = fp = fn = 0
    latencies: List[float] = []
    occ_history: List[int] = []
    sample_annotated = None

    for idx, (frame, gt_boxes) in enumerate(frames_and_gt):
        t0 = time.perf_counter()
        proc = preprocessor.process(frame)
        dets = strategy.detect(proc)
        dets, crossings = tracker.update(dets, camera_id="cam_entrance_01")
        latencies.append((time.perf_counter() - t0) * 1000.0)
        occ_history.append(tracker.current_occupancy)

        matched_gt = set()
        for d in dets:
            d_box = (d.x_min, d.y_min, d.x_max, d.y_max)
            best_iou, best_j = 0.0, -1
            for j, g in enumerate(gt_boxes):
                if j in matched_gt:
                    continue
                iou = _compute_iou(d_box, g)
                if iou > best_iou:
                    best_iou, best_j = iou, j
            if best_iou >= 0.40 and best_j >= 0:
                tp += 1
                matched_gt.add(best_j)
            else:
                fp += 1
        fn += len(gt_boxes) - len(matched_gt)

        if idx == 18:
            sample_annotated = annotate_store_frame(
                proc, dets, settings.counting_line_y,
                tracker.total_entered, tracker.total_exited,
                tracker.current_occupancy, crossings,
            )

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-9, precision + recall)
    avg_ms = sum(latencies) / max(1, len(latencies))
    fps = 1000.0 / max(0.1, avg_ms)

    return {
        "strategy": strategy_name,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "avg_latency_ms": round(avg_ms, 2),
        "fps": round(fps, 1),
        "counted_entered": tracker.total_entered,
        "counted_exited": tracker.total_exited,
        "final_occupancy": tracker.current_occupancy,
        "occ_history": occ_history,
        "sample_annotated": sample_annotated,
    }


def run_benchmark() -> Dict:
    # Строим детерминированную 40-кадровую сцену с 4 входящими и 1 выходящим покупателем
    frames_and_gt = []
    for t in range(40):
        people = []
        # Посетитель 1: входит сверху вниз (y: 120 -> 360)
        if 0 <= t <= 24:
            people.append((180, 120 + t * 10, 44, 96))
        # Посетитель 2: входит сверху вниз (y: 110 -> 350)
        if 4 <= t <= 28:
            people.append((320, 110 + (t - 4) * 10, 46, 98))
        # Посетитель 3: входит сверху вниз (y: 130 -> 370)
        if 8 <= t <= 32:
            people.append((460, 130 + (t - 8) * 10, 42, 92))
        # Посетитель 4: выходит снизу вверх (y: 360 -> 120)
        if 14 <= t <= 38:
            people.append((250, 360 - (t - 14) * 10, 44, 94))

        frame = synthesize_store_frame(people, settings.frame_width, settings.frame_height, settings.counting_line_y)
        gt_boxes = [
            (cx - bw // 2, cy - bh // 2, cx + bw // 2, cy + bh // 2)
            for (cx, cy, bw, bh) in people
        ]
        frames_and_gt.append((frame, gt_boxes))

    gt_entered = 3
    gt_exited = 1

    base_res = _evaluate_strategy("MOG2 Background Subtraction (Baseline)", MOG2BaselineStrategy(), frames_and_gt)
    main_res = _evaluate_strategy("YOLOv8 + CentroidIoU Tracker", YOLOv8PersonStrategy(), frames_and_gt)

    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fig_dir = os.path.join(project_dir, "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)

    if main_res["sample_annotated"] is not None:
        cv2.imwrite(os.path.join(fig_dir, "sample_annotated_frame.jpg"), main_res["sample_annotated"])

    # График загрузки магазина по кадрам
    fig, ax = plt.subplots(figsize=(8.5, 4.0))
    ax.plot(range(len(main_res["occ_history"])), main_res["occ_history"], marker="o", linewidth=2, label="Occupancy (Main Tracker)")
    ax.plot(range(len(base_res["occ_history"])), base_res["occ_history"], linestyle="--", linewidth=1.6, label="Occupancy (MOG2 Baseline)")
    ax.set_title("Store Occupancy Dynamics Over 40-Frame Sequence")
    ax.set_xlabel("Frame Index")
    ax.set_ylabel("People Inside Store")
    ax.grid(alpha=0.3)
    ax.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "occupancy_chart.png"), dpi=150)
    plt.close(fig)

    metrics = {
        "frames_evaluated": len(frames_and_gt),
        "ground_truth_entered": gt_entered,
        "ground_truth_exited": gt_exited,
        "baseline": {k: v for k, v in base_res.items() if k not in ("occ_history", "sample_annotated")},
        "main_model": {k: v for k, v in main_res.items() if k not in ("occ_history", "sample_annotated")},
    }
    metrics["baseline"]["counting_mae"] = round(
        (abs(base_res["counted_entered"] - gt_entered) + abs(base_res["counted_exited"] - gt_exited)) / 2.0, 2
    )
    metrics["main_model"]["counting_mae"] = round(
        (abs(main_res["counted_entered"] - gt_entered) + abs(main_res["counted_exited"] - gt_exited)) / 2.0, 2
    )

    out_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), "metrics.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    print("CV Benchmark complete:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    run_benchmark()
