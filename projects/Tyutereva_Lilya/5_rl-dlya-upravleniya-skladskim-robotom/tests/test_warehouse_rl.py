from fastapi.testclient import TestClient
from api.main import app
from models import RobotOperationalState
from patterns.command import CommandInvoker, MoveRobotCommand
from patterns.factory import AgentFactory, WarehouseLayoutFactory
from patterns.state import IdleState

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "healthy"


def test_warehouse_env_reset_and_collision():
    env = WarehouseLayoutFactory.create_env("standard")
    obs, info = env.reset()
    assert len(obs) == 6
    assert env.robot_pos == (0, 0)
    # Шаг вверх из (0, 0) должен вызвать столкновение со стеной
    _, reward, term, _, step_info = env.step(0)
    assert step_info["collision"] is True
    assert reward < 0
    assert term is False


def test_state_and_command_patterns():
    env = WarehouseLayoutFactory.create_env("standard")
    env.reset()
    invoker = CommandInvoker()
    st = IdleState()
    _, _, _, info = invoker.run_command(MoveRobotCommand(3), env)  # RIGHT -> (0,1)
    assert len(invoker.history) == 1
    st = st.next_state(carrying=info["carrying"], collision=info["collision"], delivered=info["delivered"])
    assert st.name == RobotOperationalState.NAVIGATING_TO_PICKUP


def test_trained_rl_agent_completes_delivery_via_api():
    resp = client.post("/api/v1/episodes/run?policy_name=q_learning&layout=standard")
    assert resp.status_code == 200
    data = resp.json()
    assert data["delivered"] is True
    assert data["final_state"] == RobotOperationalState.DELIVERED.value
    assert data["steps_taken"] <= 35

    telem = client.get("/api/v1/telemetry")
    assert telem.status_code == 200
    assert telem.json()["total_events"] >= data["steps_taken"]


def test_policy_act_and_factory():
    policy = AgentFactory.create_policy("q_learning")
    assert policy is not None
    resp = client.post(
        "/api/v1/policy/act",
        json={"robot_x": 0, "robot_y": 0, "carrying": False, "dynamic_x": 4, "dynamic_y": 2, "strategy": "q_learning"},
    )
    assert resp.status_code == 200
    assert resp.json()["action_name"] in {"UP", "DOWN", "LEFT", "RIGHT"}
