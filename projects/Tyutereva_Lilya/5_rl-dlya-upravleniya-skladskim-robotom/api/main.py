from typing import List
from fastapi import FastAPI, HTTPException, Query
from config import settings
from models import (
    EpisodeRunResponse,
    PolicyActRequest,
    PolicyActResponse,
    RobotAction,
    TelemetryEvent,
)
from patterns.command import CommandInvoker, MoveRobotCommand
from patterns.factory import AgentFactory, WarehouseLayoutFactory
from patterns.observer import CollisionAlertObserver, KafkaTelemetryObserver, TelemetrySubject
from patterns.state import IdleState

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Policy Server и симулятор управления складским роботом на базе RL + Kafka телеметрии",
)

telemetry_obs = KafkaTelemetryObserver()
collision_obs = CollisionAlertObserver()
subject = TelemetrySubject()
subject.attach(telemetry_obs)
subject.attach(collision_obs)

active_policy_name = "q_learning"
active_policy = AgentFactory.create_policy("q_learning")


@app.post("/api/v1/policy/act", response_model=PolicyActResponse, tags=["Policy Inference"])
def predict_action(req: PolicyActRequest):
    """Возвращает оптимальное действие для текущего состояния робота."""
    env = WarehouseLayoutFactory.create_env()
    near_dyn = 1 if abs(req.robot_x - req.dynamic_x) + abs(req.robot_y - req.dynamic_y) <= 2 else 0
    state_key = (req.robot_x, req.robot_y, int(req.carrying), near_dyn)
    policy = AgentFactory.create_policy(req.strategy) if req.strategy != active_policy_name else active_policy
    action_idx, q_vals = policy.select_action(state_key, env)
    state_obj = IdleState().next_state(carrying=req.carrying, collision=False, delivered=False)
    return PolicyActResponse(
        action=action_idx,
        action_name=RobotAction(action_idx).name,
        operational_state=state_obj.name,
        q_values=q_vals,
    )


@app.post("/api/v1/episodes/run", response_model=EpisodeRunResponse, tags=["Simulation"])
def run_episode(
    policy_name: str = Query("q_learning", pattern="^(q_learning|ppo|greedy_baseline|random)$"),
    layout: str = Query("standard", pattern="^(standard|dense)$"),
):
    """Выполняет полный эпизод доставки груза в симуляторе с публикацией телеметрии."""
    env = WarehouseLayoutFactory.create_env(layout=layout)
    policy = AgentFactory.create_policy(policy_name)
    invoker = CommandInvoker()
    state_obj = IdleState()

    _, info = env.reset(seed=42)
    trajectory = [env.robot_pos]
    total_reward = 0.0
    delivered = False

    for step_idx in range(1, env.max_steps + 1):
        action_idx, _ = policy.select_action(info["state_key"], env)
        cmd = MoveRobotCommand(action_idx)
        r, term, trunc, info = invoker.run_command(cmd, env)
        total_reward += r
        trajectory.append(env.robot_pos)
        state_obj = state_obj.next_state(
            carrying=info["carrying"],
            collision=info["collision"],
            delivered=info["delivered"],
        )
        subject.notify(
            TelemetryEvent(
                step=step_idx,
                robot_pos=env.robot_pos,
                action=RobotAction(action_idx).name,
                reward=round(r, 3),
                carrying=info["carrying"],
                operational_state=state_obj.name,
                collision=info["collision"],
            )
        )
        if term:
            delivered = True
            break
        if trunc:
            break

    return EpisodeRunResponse(
        policy_name=policy_name,
        delivered=delivered,
        steps_taken=env.step_count,
        total_reward=round(total_reward, 2),
        collisions=env.collisions,
        trajectory=trajectory,
        final_state=state_obj.name,
    )


@app.get("/api/v1/telemetry", tags=["Telemetry"])
def get_telemetry(limit: int = Query(50, ge=1, le=200)):
    """Последние события телеметрии и столкновений из Kafka-наблюдателя."""
    return {
        "total_events": len(telemetry_obs.published),
        "collision_alerts": len(collision_obs.collision_alerts),
        "recent_events": telemetry_obs.published[-limit:],
    }


@app.post("/api/v1/strategy", tags=["Configuration"])
def switch_policy(kind: str = Query(..., pattern="^(q_learning|ppo|greedy_baseline|random)$")):
    global active_policy, active_policy_name
    active_policy_name = kind
    active_policy = AgentFactory.create_policy(kind)
    return {"status": "ok", "active_policy": active_policy_name}


@app.get("/api/v1/health", tags=["System"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.app_name,
        "active_policy": active_policy_name,
        "grid_size": settings.grid_size,
    }
