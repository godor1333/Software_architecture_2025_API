import os
import cv2
from fastapi.testclient import TestClient
from api.main import app, pipeline
from config import settings
from models import FrameProcessingResult
from patterns.observer import OvercrowdingAlertObserver
from patterns.repository import InMemoryCountingRepository
from patterns.strategy import YOLOv8OnnxStrategy

client = TestClient(app)


def _read_real_video_frame(frame_index: int = 2700):
    cap = cv2.VideoCapture(settings.sample_video_path)
    assert cap.isOpened(), "Sample store video must exist"
    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
    ok, frame = cap.read()
    cap.release()
    assert ok and frame is not None
    return frame


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["yolo_weights_loaded"] is True


def test_yolov8_detects_real_shoppers_on_video_frame():
    frame = _read_real_video_frame(2700)
    strategy = YOLOv8OnnxStrategy()
    dets = strategy.detect(frame)
    assert len(dets) >= 3
    assert all(d.confidence >= settings.confidence_threshold for d in dets)


def test_tracker_tracks_real_video_sequence_and_crossings():
    cap = cv2.VideoCapture(settings.sample_video_path)
    assert cap.isOpened()
    pipeline.reset_camera("cam_test_seq")
    last_res = None
    for fno in range(500, 3500, 30):
        cap.set(cv2.CAP_PROP_POS_FRAMES, fno)
        ok, frame = cap.read()
        if not ok:
            break
        last_res = pipeline.run("cam_test_seq", fno, frame, save_frame=False)
    cap.release()
    assert last_res is not None
    assert (last_res.total_entered + last_res.total_exited) >= 1


def test_overcrowding_observer_triggers_alert():
    repo = InMemoryCountingRepository()
    obs = OvercrowdingAlertObserver(repo, threshold=4)
    fake_res = FrameProcessingResult(
        frame_id="f1",
        camera_id="cam_test",
        frame_index=1,
        people_detected=5,
        detections=[],
        current_occupancy=5,
        total_entered=5,
        total_exited=0,
    )
    obs.on_frame_counted(fake_res)
    alerts = repo.get_alerts()
    assert len(alerts) == 1
    assert alerts[0].current_occupancy == 5


def test_upload_real_frame_and_video_endpoint():
    frame = _read_real_video_frame(2700)
    ok, buf = cv2.imencode(".jpg", frame)
    assert ok
    resp = client.post(
        "/api/v1/frames/process?camera_id=cam_api_real&save_annotated=true",
        files={"file": ("store_frame.jpg", buf.tobytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["people_detected"] >= 3
    assert data["annotated_frame_path"].startswith("s3://")

    vid_resp = client.post("/api/v1/videos/process?camera_id=cam_vid_api&start_frame=1200&max_frames=10&stride=30")
    assert vid_resp.status_code == 200
    assert len(vid_resp.json()) == 10

    analytics = client.get("/api/v1/analytics/occupancy")
    assert analytics.status_code == 200
    assert analytics.json()["total_frames_processed"] >= 11


def test_strategy_switch_endpoint():
    r1 = client.post("/api/v1/strategy?mode=mog2_baseline")
    assert r1.status_code == 200
    r2 = client.post("/api/v1/strategy?mode=yolov8n_onnx")
    assert r2.status_code == 200


def test_standalone_video_writer_pipeline(tmp_path):
    from cv.video_counter import process_store_video_file
    out_vid = tmp_path / "out_demo.mp4"
    summary = process_store_video_file(
        video_path=settings.sample_video_path,
        output_path=str(out_vid),
        max_frames=12,
        stride=60,
    )
    assert summary["frames_processed"] == 12
    assert out_vid.exists() and out_vid.stat().st_size > 1000
