from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MT_", env_file=ROOT / ".env", extra="ignore")

    llm_mode: Literal["fake", "live"] = "fake"
    llm_base_url: str = "https://api.openai-next.com/v1"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "claude-sonnet-5-5"
    # Some newer OpenAI models want "max_completion_tokens" here instead.
    llm_max_tokens_field: str = "max_tokens"
    llm_max_tokens: int = 12_000
    llm_timeout_seconds: float = 240
    # One analysis, or one arm of one comparison, stops when it passes this.
    llm_token_budget: int = 120_000
    scenarios_dir: Path = ROOT / "scenarios"
    cases_dir: Path = ROOT / "cases"
