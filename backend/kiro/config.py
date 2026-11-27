"""Runtime configuration, read once from environment variables (see ../.env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv() -> None:
    """Minimal .env loader (repo root or backend/), never overrides real env vars."""
    for candidate in (Path.cwd() / ".env", Path(__file__).resolve().parents[2] / ".env"):
        if not candidate.exists():
            continue
        for raw in candidate.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        break


_load_dotenv()


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str = os.environ.get(
        "DATABASE_URL", f"sqlite:///{Path(__file__).resolve().parents[1] / 'kiro.db'}"
    )
    shop_token: str = os.environ.get("KIRO_SHOP_TOKEN", "dev-shop-token")
    shop_id: str = os.environ.get("KIRO_SHOP_ID", "shop-demo")
    cors_origins: list[str] = field(
        default_factory=lambda: os.environ.get(
            "KIRO_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
    )

    # Speech-to-text (Wispr Flow) and text-to-speech (Sarvam, Indian voices)
    wispr_api_key: str | None = os.environ.get("WISPR_API_KEY") or None
    wispr_url: str = os.environ.get(
        "WISPR_URL", "https://platform-api.wisprflow.ai/api/v1/dash/api"
    )
    sarvam_api_key: str | None = os.environ.get("SARVAM_API_KEY") or None
    sarvam_tts_url: str = os.environ.get("SARVAM_TTS_URL", "https://api.sarvam.ai/text-to-speech")
    sarvam_model: str = os.environ.get("SARVAM_TTS_MODEL", "bulbul:v2")
    sarvam_speaker: str = os.environ.get("SARVAM_TTS_SPEAKER", "anushka")

    # LLM fallback for turns Jev can't route confidently
    llm_model: str = os.environ.get("KIRO_LLM_MODEL", "claude-opus-5-5")
    llm_enabled: bool = os.environ.get("KIRO_LLM_ENABLED", "1") == "1"
    llm_timeout_s: float = _f("KIRO_LLM_TIMEOUT_S", 4.0)

    # Dialogue thresholds
    confirm_countdown_ms: int = int(_f("KIRO_CONFIRM_COUNTDOWN_MS", 4000))
    question_timeout_ms: int = int(_f("KIRO_QUESTION_TIMEOUT_MS", 8000))
    large_total_rupees: float = _f("KIRO_LARGE_TOTAL", 2000)
    price_deviation_ratio: float = _f("KIRO_PRICE_DEVIATION", 0.5)
    jev_min_confidence: float = _f("KIRO_JEV_MIN_CONFIDENCE", 0.55)
    counter_save_confidence: float = _f("KIRO_COUNTER_HIGH", 0.8)
    counter_tray_confidence: float = _f("KIRO_COUNTER_MEDIUM", 0.5)

    # Voice pipeline hints served to the client
    preroll_ms: int = 400
    end_pause_ms: int = 700
    max_wait_ms: int = 2000
    barge_in_ms: int = 500

    @property
    def anthropic_available(self) -> bool:
        return self.llm_enabled and bool(
            os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        )


settings = Settings()
