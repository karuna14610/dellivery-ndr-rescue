"""Settings are read from the environment at call time so tests can override them."""
import os


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


class Settings:
    @property
    def tms_base_url(self) -> str:
        return os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")

    @property
    def tms_api_key(self) -> str:
        return os.getenv("TMS_API_KEY", "")

    @property
    def db_path(self) -> str:
        return os.getenv("DB_PATH", "data/app.db")

    @property
    def enable_eval_hooks(self) -> bool:
        return _flag("ENABLE_EVAL_HOOKS")

    @property
    def anthropic_api_key(self) -> str:
        return os.getenv("ANTHROPIC_API_KEY", "")

    @property
    def llm_model(self) -> str:
        return os.getenv("LLM_MODEL", "claude-haiku-5-5")

    @property
    def tms_rpm(self) -> int:
        return int(os.getenv("TMS_RPM", "24"))  # TMS limit is 30/min; stay under it

    @property
    def reminder_after_s(self) -> int:
        return int(os.getenv("REMINDER_AFTER_SECONDS", "1800"))

    @property
    def auto_ingest_s(self) -> int:
        return int(os.getenv("AUTO_INGEST_SECONDS", "0"))

    @property
    def ops_token(self) -> str:
        return os.getenv("OPS_TOKEN", "")

    # Cost model for "rupees per rescued shipment" (assumptions, override via env)
    @property
    def usd_inr(self) -> float:
        return float(os.getenv("USD_INR", "85"))

    @property
    def llm_in_usd_per_mtok(self) -> float:
        return float(os.getenv("LLM_IN_USD_PER_MTOK", "1.0"))

    @property
    def llm_out_usd_per_mtok(self) -> float:
        return float(os.getenv("LLM_OUT_USD_PER_MTOK", "5.0"))


settings = Settings()
