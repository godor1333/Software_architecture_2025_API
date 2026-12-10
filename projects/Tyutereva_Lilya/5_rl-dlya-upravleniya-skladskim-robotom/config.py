import os
from pydantic import BaseModel


class Settings(BaseModel):
    app_name: str = "Warehouse Robot RL Navigation & Telemetry Service"
    app_version: str = "1.0.0"
    environment: str = os.getenv("ENVIRONMENT", "development")

    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8004"))

    grid_size: int = 8
    max_episode_steps: int = 80
    train_episodes: int = 2500

    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_topic_telemetry: str = "robot.telemetry"
    kafka_topic_collisions: str = "robot.collision_alerts"
    kafka_topic_episodes: str = "robot.episodes"


settings = Settings()
