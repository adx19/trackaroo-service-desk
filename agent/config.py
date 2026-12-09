"""Settings from the environment. The agent reads only these variables."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    llm_provider: Literal["groq", "gemini", "openrouter", "ollama"] = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str | None = None  # only for a self-hosted Ollama
    llm_rpm: int | None = None
    llm_tpm: int | None = None
    llm_cache_dir: Path | None = None  # dev only: unset = no disk cache
    llm_ledger: Path | None = None  # dev only: per-call usage log for the quota guard
    mock_tools_url: str = "http://localhost:8081"
    deadline_s: float = 110.0
    confidence_floor: float = 0.5
    # public demo site only (off by default): new-chat limits and the chats shown at start
    public_demo: bool = False
    demo_day_limit: int = 20
    demo_hour_limit: int = 3
    preload_path: Path | None = None
