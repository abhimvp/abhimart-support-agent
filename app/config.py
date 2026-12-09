from decimal import Decimal
from dotenv import load_dotenv
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

load_dotenv()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    gemini_api_key: SecretStr
    gemini_model: str = "gemini-3.5-flash-lite"
    # The eval faithfulness judge. Its own setting, so it uses another model's
    # daily quota; any model used here is calibrated first (evals/calibrate_judge.py).
    # gemini-3.1-flash-lite agreed with all 30 human labels on 2026-12-09.
    judge_model: str = "gemini-3.1-flash-lite"
    jwt_secret: SecretStr
    jwt_expire_minutes: int = 30
    # Refunds above this wait for staff approval; at or below it they are approved at once.
    refund_review_threshold: Decimal = Decimal("200.00")


settings = Settings()
