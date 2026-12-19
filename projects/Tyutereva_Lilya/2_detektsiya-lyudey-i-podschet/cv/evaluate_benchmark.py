import json
import os
import time
from typing import Dict, List
import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from config import settings
from cv.detector import annotate_store_frame
from cv.preprocessor import FramePreprocessor
from cv.tracker import IoUCentroidTracker
from patterns.strategy import MOG2BaselineStrategy, YOLOv8OnnxStrategy


def run_benchmark(start_frame: int = 500, end_frame: int = 3800, stride: int = 15) -> Dict:
    """Прогоняет реальное видео data/retail_entrance.mp4 через YOLOv8n и baseline MOG2."""
    if not os.path.exists(settings.sample_video_path):
        raise FileNotFoundError(f"Video file not found: {settings.sample_video_path}")

    cap = cv2.VideoCapture(settings.sample_video_path)
    frames: List[tuple] = []
    fno = 0
    while True:
        ret, frame = cap.read()
        if not ret or fno > end_frame:
            break
        if fno >= start_frame and (fno - start_frame) % stride == 0:
            frames.append((fno, frame))
        fno += 1
    cap.release()

    preprocessor = FramePreprocessor((settings.frame_width, settings.frame_height))
    yolo = YOLOv8OnnxStrategy()
    mog2 = MOG2BaselineStrategy()

    yolo_tracker = IoUCentroidTracker(line_y=settings.counting_line_y)
    mog2_tracker = IoUCentroidTracker(line_y=settings.counting_line_y)

    yolo_lat, mog2_lat = [], []
    yolo_counts, mog2_counts = [], []
    yolo_confs: List[float] = []
    yolo_occ_hist = []
    frame_indices = []
    annotated_samples = {}

    for idx, (frame_no, raw) in enumerate(frames):
        proc = preprocessor.process(raw)
        frame_indices.append(frame_no)

        t0 = time.perf_counter()
        y_dets = yolo.detect(proc)
        y_dets, y_cross = yolo_tracker.update(y_dets, camera_id="cam_retail_01")
        yolo_lat.append((time.perf_counter() - t0) * 1000.0)
        yolo_counts.append(len(y_dets))
        yolo_occ_hist.append(yolo_tracker.current_occupancy)
        yolo_confs.extend(d.confidence for d in y_dets)

        t1 = time.perf_counter()
        m_dets = mog2.detect(proc)
        m_dets, _ = mog2_tracker.update(m_dets, camera_id="cam_retail_01")
        mog2_lat.append((time.perf_counter() - t1) * 1000.0)
        mog2_counts.append(len(m_dets))

        # Сохраняем показательные реальные кадры с детекциями и траекториями
        if frame_no in (1490, 2690) or (len(y_dets) >= 4 and len(annotated_samples) < 2 and frame_no > 2000):
            key = "sample_annotated_frame.jpg" if not annotated_samples else "sample_annotated_frame_2.jpg"
            annotated_samples[key] = annotate_store_frame(
                proc,
                y_dets,
                settings.counting_line_y,
                yolo_tracker.total_entered,
                yolo_tracker.total_exited,
                yolo_tracker.current_occupancy,
                y_cross,
                trajectories=yolo_tracker.get_trajectories_dict(),
            )

    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fig_dir = os.path.join(project_dir, "reports", "figures")
    os.makedirs(fig_dir, exist_ok=True)

    for fname, img in annotated_samples.items():
        cv2.imwrite(os.path.join(fig_dir, fname), img)

    # График обнаруженных покупателей по реальному видеопотоку (YOLOv8n vs MOG2)
    fig, axes = plt.subplots(2, 1, figsize=(9.5, 5.8), sharex=True)
    axes[0].plot(frame_indices, yolo_counts, color="#2b6cb0", linewidth=2, label="YOLOv8n ONNX (people in frame)")
    axes[0].plot(frame_indices, mog2_counts, color="#dd6b20", linestyle="--", alpha=0.85, label="MOG2 Baseline (foreground blobs)")
    axes[0].set_ylabel("Detected Objects")
    axes[0].set_title("Real Retail Store Video Analysis (retail_entrance.mp4)")
    axes[0].legend(loc="upper left")
    axes[0].grid(alpha=0.3)

    axes[1].plot(frame_indices, yolo_occ_hist, color="#2f855a", linewidth=2, label="Cumulative In-Aisle Occupancy")
    axes[1].set_xlabel("Video Frame Index (59.94 fps source, stride=15)")
    axes[1].set_ylabel("Occupancy Balance")
    axes[1].legend(loc="upper left")
    axes[1].grid(alpha=0.3)

    plt.tight_layout()
    plt.savefig(os.path.join(fig_dir, "occupancy_chart.png"), dpi=150)
    plt.close(fig)

    y_avg_ms = sum(yolo_lat) / max(1, len(yolo_lat))
    m_avg_ms = sum(mog2_lat) / max(1, len(mog2_lat))

    metrics = {
        "video_source": "data/retail_entrance.mp4",
        "frames_evaluated": len(frames),
        "stride": stride,
        "yolov8n_onnx": {
            "avg_latency_ms": round(y_avg_ms, 2),
            "fps": round(1000.0 / max(0.1, y_avg_ms), 1),
            "mean_confidence": round(sum(yolo_confs) / max(1, len(yolo_confs)), 4),
            "avg_people_per_frame": round(sum(yolo_counts) / max(1, len(yolo_counts)), 2),
            "max_people_in_frame": max(yolo_counts) if yolo_counts else 0,
            "unique_tracks": yolo_tracker._next_id - 1,
            "counted_entered": yolo_tracker.total_entered,
            "counted_exited": yolo_tracker.total_exited,
        },
        "mog2_baseline": {
            "avg_latency_ms": round(m_avg_ms, 2),
            "fps": round(1000.0 / max(0.1, m_avg_ms), 1),
            "avg_blobs_per_frame": round(sum(mog2_counts) / max(1, len(mog2_counts)), 2),
            "max_blobs_in_frame": max(mog2_counts) if mog2_counts else 0,
            "counted_entered": mog2_tracker.total_entered,
            "counted_exited": mog2_tracker.total_exited,
        },
    }

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    print("Real-video CV Benchmark complete:", json.dumps(metrics, ensure_ascii=False, indent=2))
    return metrics


if __name__ == "__main__":
    run_benchmark()
