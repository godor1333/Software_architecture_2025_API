import cv2
from fastapi.testclient import TestClient
from api.main import app, pipeline
from config import settings
from cv.detector import synthesize_store_frame
from models import FrameProcessingResult
from patterns.observer import OvercrowdingAlertObserver
from patterns.repository import InMemoryCountingRepository
from patterns.strategy import YOLOv8PersonStrategy

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_detector_finds_multiple_shoppers():
    frame = synthesize_store_frame([(180, 170, 44, 94), (400, 310, 44, 94)], 640, 480, 240)
    strategy = YOLOv8PersonStrategy()
    dets = strategy.detect(frame)
    assert len(dets) == 2


def test_tracker_counts_enter_and_exit_crossings():
    # Человек движется сверху вниз через линию y=240
    for step_y in [180, 210, 235, 255, 285]:
        frame = synthesize_store_frame([(250, step_y, 44, 94)], 640, 480, 240)
        res = pipeline.run("cam_unit_enter", step_y, frame, save_frame=False)
    assert res.total_entered >= 1

    # Человек движется снизу вверх через линию y=240
    for step_y in [300, 270, 245, 220, 190]:
        frame = synthesize_store_frame([(360, step_y, 44, 94)], 640, 480, 240)
        res_out = pipeline.run("cam_unit_enter", 1000 - step_y, frame, save_frame=False)
    assert res_out.total_exited >= 1


def test_overcrowding_observer_triggers_alert():
    repo = InMemoryCountingRepository()
    obs = OvercrowdingAlertObserver(repo, threshold=5)
    fake_res = FrameProcessingResult(
        frame_id="f1",
        camera_id="cam_test",
        frame_index=1,
        people_detected=6,
        detections=[],
        current_occupancy=6,
        total_entered=6,
        total_exited=0,
    )
    obs.on_frame_counted(fake_res)
    alerts = repo.get_alerts()
    assert len(alerts) == 1
    assert alerts[0].current_occupancy == 6


def test_upload_frame_api_and_analytics():
    frame = synthesize_store_frame([(280, 200, 44, 94)], 640, 480, 240)
    ok, buf = cv2.imencode(".jpg", frame)
    assert ok
    resp = client.post(
        "/api/v1/frames/process?camera_id=cam_api_01&save_annotated=true",
        files={"file": ("frame.jpg", buf.tobytes(), "image/jpeg")},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["people_detected"] >= 1
    assert data["annotated_frame_path"] is not None

    sim = client.post("/api/v1/streams/simulate?camera_id=cam_sim_api&frames=12")
    assert sim.status_code == 200
    assert len(sim.json()) == 12

    analytics = client.get("/api/v1/analytics/occupancy")
    assert analytics.status_code == 200
    assert analytics.json()["total_frames_processed"] >= 13


def test_strategy_switch_endpoint():
    r1 = client.post("/api/v1/strategy?mode=mog2_baseline")
    assert r1.status_code == 200
    r2 = client.post("/api/v1/strategy?mode=yolov8")
    assert r2.status_code == 200
