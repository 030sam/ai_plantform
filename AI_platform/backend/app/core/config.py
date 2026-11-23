import os
from typing import List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "AI Platform Local"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    LLM_MODE: str = "mock"  # 'live' 或 'mock'

    # 服務綁定（硬性規範：一律綁定 127.0.0.1）
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # CORS 允許來源 (支援逗號分隔字串或 JSON 陣列)
    CORS_ORIGINS: Union[str, List[str]] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

    @property
    def cors_origins_list(self) -> List[str]:
        if isinstance(self.CORS_ORIGINS, str):
            val = self.CORS_ORIGINS.strip()
            if val.startswith("[") and val.endswith("]"):
                import json
                try:
                    return json.loads(val)
                except Exception:
                    pass
            return [x.strip() for x in val.split(",") if x.strip()]
        return self.CORS_ORIGINS

    # 資料庫連線
    DATABASE_URL: str = "mysql+aiomysql://ai_platform:your_db_password@127.0.0.1:3306/ai_platform?charset=utf8mb4"
    TEST_DATABASE_URL: str = "mysql+aiomysql://ai_platform:your_db_password@127.0.0.1:3306/ai_platform_test?charset=utf8mb4"

    # 金鑰加密 Master Key
    FERNET_MASTER_KEY: str = ""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
