import os
from typing import Optional
import cv2
from config import settings
from cv.detector import annotate_store_frame
from cv.preprocessor import FramePreprocessor
from cv.tracker import IoUCentroidTracker
from patterns.strategy import YOLOv8OnnxStrategy


def process_store_video_file(
    video_path: str = settings.sample_video_path,
    output_path: Optional[str] = None,
    max_frames: int = 120,
    stride: int = 15,
) -> dict:
    """Обработка видеопотока магазина с помощью предобученной YOLOv8n, трекера и записью размеченного видео."""
    detector = YOLOv8OnnxStrategy()
    preprocessor = FramePreprocessor((settings.frame_width, settings.frame_height))
    tracker = IoUCentroidTracker(line_y=settings.counting_line_y)

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise FileNotFoundError(f"Cannot open video: {video_path}")

    writer = None
    if output_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(output_path, fourcc, 10.0, (settings.frame_width, settings.frame_height))

    processed = 0
    fno = 0
    try:
        while processed < max_frames:
            ret, frame = cap.read()
            if not ret:
                break
            if fno % stride == 0:
                proc = preprocessor.process(frame)
                dets = detector.detect(proc)
                dets, crossings = tracker.update(dets, camera_id="cam_retail_01")
                annotated = annotate_store_frame(
                    proc,
                    dets,
                    settings.counting_line_y,
                    tracker.total_entered,
                    tracker.total_exited,
                    tracker.current_occupancy,
                    crossings,
                    trajectories=tracker.get_trajectories_dict(),
                )
                if writer is not None:
                    writer.write(annotated)
                processed += 1
            fno += 1
    finally:
        cap.release()
        if writer is not None:
            writer.release()

    return {
        "frames_processed": processed,
        "entered": tracker.total_entered,
        "exited": tracker.total_exited,
        "occupancy": tracker.current_occupancy,
        "output_path": output_path,
    }


if __name__ == "__main__":
    summary = process_store_video_file(
        video_path=settings.sample_video_path,
        output_path="storage_frames/annotated_retail.mp4",
        max_frames=90,
        stride=20,
    )
    print("Video processing summary:", summary)
