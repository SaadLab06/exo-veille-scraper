from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    deepseek_api_key: str = Field(..., alias="DEEPSEEK_API_KEY")
    deepseek_model: str = Field("deepseek-v4-pro", alias="DEEPSEEK_MODEL")
    deepseek_fallback_model: str = Field("deepseek-chat", alias="DEEPSEEK_FALLBACK_MODEL")

    airtable_pat: str = Field(..., alias="AIRTABLE_PAT")
    airtable_base_id: str = Field(..., alias="AIRTABLE_BASE_ID")
    airtable_table_acteurs: str = Field("Acteurs", alias="AIRTABLE_TABLE_ACTEURS")

    log_level: str = Field("INFO", alias="LOG_LEVEL")
    max_iterations: int = Field(8, alias="MAX_ITERATIONS")
    saturation_threshold: float = Field(0.05, alias="SATURATION_THRESHOLD")
    max_cost_usd: float = Field(5.00, alias="MAX_COST_USD")

    serpapi_key: str | None = Field(None, alias="SERPAPI_KEY")


settings = Settings()
