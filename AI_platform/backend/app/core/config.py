import os
from pathlib import Path
from typing import List, Optional, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parents[3] / "storage"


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

    # Phase 2 PDF 儲存與解析設定
    STORAGE_DIR: str = str(DEFAULT_STORAGE_DIR)
    MAX_UPLOAD_MB: int = 20
    MAX_PDF_PAGES: int = 500
    PDF_SCAN_AVG_CHARS: int = 50
    DIRECT_CONFIRM_TOKEN_THRESHOLD: Optional[int] = None
    PDF_PARSE_TIMEOUT_SECONDS: int = 60

    @field_validator("STORAGE_DIR", mode="before")
    @classmethod
    def _default_storage_dir(cls, v):
        if v is None or str(v).strip() == "":
            return str(DEFAULT_STORAGE_DIR)
        return str(v)

    @field_validator("DIRECT_CONFIRM_TOKEN_THRESHOLD", mode="before")
    @classmethod
    def _empty_threshold_to_none(cls, v):
        if v is None or (isinstance(v, str) and v.strip() == ""):
            return None
        return int(v)

    @property
    def storage_path(self) -> Path:
        return Path(self.STORAGE_DIR).resolve()

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
