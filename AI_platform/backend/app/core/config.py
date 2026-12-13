import os
from pathlib import Path
from typing import List, Optional, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_STORAGE_DIR = Path(__file__).resolve().parents[3] / "storage"
# D-071：只讀 AI_platform/.env（絕對路徑）。原本依目前資料夾找 .env、../.env、../../.env，
# 而且後面的檔案優先：從 AI_platform 執行遷移時，專案上一層資料夾若剛好有別的 .env，會蓋掉資料庫連線與 Master Key。
APP_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
# D-041：本地 Embedding 模型存放位置（AI_platform/models/embedding，不進版控，#11、#26）
DEFAULT_EMBEDDING_DIR = Path(__file__).resolve().parents[3] / "models" / "embedding"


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

    # D-055（掃描 L1）：允許的 Host 標頭（逗號分隔或 JSON 陣列）。擋掉 DNS rebinding：
    # 惡意網站把自己的網域解析到 127.0.0.1 時，瀏覽器送來的 Host 會是那個網域，後端直接回 400。
    TRUSTED_HOSTS: Union[str, List[str]] = ["127.0.0.1", "localhost"]

    # D-070：/docs、/redoc（Swagger／ReDoc 頁面）與 /openapi.json 預設關閉。這兩頁會從 cdn.jsdelivr.net 載入外部程式，
    # 而它們和 API 是同一個來源（127.0.0.1:8000），外部程式一旦被竄改就能操作整個 API。需要時在 .env 設 true。
    API_DOCS_ENABLED: bool = False

    @property
    def trusted_hosts_list(self) -> List[str]:
        if isinstance(self.TRUSTED_HOSTS, str):
            val = self.TRUSTED_HOSTS.strip()
            if val.startswith("[") and val.endswith("]"):
                import json
                try:
                    return json.loads(val)
                except Exception:
                    pass
            return [x.strip() for x in val.split(",") if x.strip()]
        return list(self.TRUSTED_HOSTS)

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

    # 第三階段模組 A：長文件問答（本地 Embedding 檢索，D-039 / D-041）
    # EMBEDDING_BACKEND：local = sentence-transformers 本機模型；fake = 測試用雜湊向量（#26）
    EMBEDDING_BACKEND: str = "local"
    EMBEDDING_MODEL: str = "intfloat/multilingual-e5-small"
    EMBEDDING_DIR: str = str(DEFAULT_EMBEDDING_DIR)
    RETRIEVAL_PASSAGE_TOKENS: int = 400
    RETRIEVAL_PASSAGE_OVERLAP_TOKENS: int = 50
    RETRIEVAL_TOP_K: int = 6
    RETRIEVAL_MAX_TOKENS: int = 3000
    # 餘弦相似度門檻（本地模型適用；低於門檻視為找不到相關段落，不呼叫模型）。
    # e5 系列分數普遍偏高：0.75 時無關問題仍會送出，PO 2026-11-29 實測改為 0.82（D-044）
    RETRIEVAL_MIN_SCORE: float = 0.82

    # 第三階段模組 C：掃描檔 OCR（D-039 / D-042）
    # TESSERACT_CMD 留空 = 自動尋找（PATH → C:\Program Files\Tesseract-OCR\tesseract.exe）
    TESSERACT_CMD: str = ""
    OCR_LANGS: str = "chi_tra+eng"
    MAX_OCR_PAGES: int = 50
    OCR_PAGE_TIMEOUT_SECONDS: int = 60
    OCR_RENDER_DPI: int = 200
    # 視覺模型 OCR：頁面轉圖解析度與每頁預估 Token（本機估算，實際以供應商回應為準）
    OCR_VISION_DPI: int = 150
    OCR_VISION_INPUT_TOKENS_PER_PAGE: int = 1800
    OCR_VISION_OUTPUT_TOKENS_PER_PAGE: int = 1500

    # 第三階段第二批模組 D：圖片輸入（D-045 / D-046）
    # 單張大小上限（MB）、像素數上限（防解壓縮炸彈）、每則訊息最多幾張
    MAX_IMAGE_MB: int = 10
    MAX_IMAGE_PIXELS: int = 40_000_000
    MAX_IMAGES_PER_MESSAGE: int = 4
    # 送出前長邊超過此值就在記憶體縮小（原檔不變）
    IMAGE_SEND_MAX_EDGE_PX: int = 2048
    # 額度預檢時每張圖片的預估輸入 Token（本機估算，實際以供應商回報為準）
    IMAGE_INPUT_TOKENS_ESTIMATE: int = 1600

    # 第三階段模組 E：圖片生成（D-049，只接自架 OpenAI 相容 /v1/images/generations）
    # 可選的尺寸（逗號分隔，寬x高）與預設尺寸；提示詞字數上限；等待生圖伺服器的秒數（本機 CPU 生圖可能要幾分鐘）
    IMAGE_GEN_SIZES: str = "256x256,512x512,768x768,1024x1024"
    IMAGE_GEN_DEFAULT_SIZE: str = "512x512"
    IMAGE_GEN_MAX_PROMPT_CHARS: int = 2000
    IMAGE_GEN_TIMEOUT_SECONDS: int = 600

    # 第三階段模組 F：網頁搜尋（D-050，Tavily；金鑰在「金鑰管理」以 provider=tavily 新增，Fernet 加密）
    # 每次最多取幾筆結果、每筆內容截斷字數、搜尋關鍵字字數上限、等待秒數、搜尋深度（basic 每次 1 credit）
    WEB_SEARCH_MAX_RESULTS: int = 5
    WEB_SEARCH_RESULT_MAX_CHARS: int = 800
    WEB_SEARCH_QUERY_MAX_CHARS: int = 400
    WEB_SEARCH_TIMEOUT_SECONDS: int = 20
    WEB_SEARCH_DEPTH: str = "basic"
    # D-053：送 Tavily 前先讓回答用的模型整理一行搜尋關鍵字（多一次模型呼叫）；設 false 則整個功能關閉、一律用原文字
    WEB_SEARCH_REWRITE_QUERY: bool = True
    # 只用於介面顯示「免費方案每月 N 次」，實際額度以 Tavily 網站為準（2026-12-02 官網：每月 1,000 credits）
    WEB_SEARCH_FREE_MONTHLY_CREDITS: int = 1000

    # D-059：所有模型的「思考」開關
    # 雲端模型開啟思考時送給 LiteLLM 的 reasoning_effort（low／medium／high）；LiteLLM 會轉成各家參數
    # （Gemini thinkingConfig、Claude thinking、OpenAI reasoning_effort）。越高越慢、思考 Token 越多（照輸出價計費）
    THINKING_REASONING_EFFORT: str = "medium"
    # 自架端點能力查詢（LM Studio /api/v1/models、Ollama /api/show、llama.cpp /props）的等待秒數與結果快取秒數
    THINKING_PROBE_TIMEOUT_SECONDS: float = 2.0
    THINKING_PROBE_CACHE_SECONDS: int = 120

    @property
    def image_gen_sizes(self) -> List[str]:
        return [s.strip().lower() for s in str(self.IMAGE_GEN_SIZES or "").split(",") if s.strip()]

    @field_validator("STORAGE_DIR", mode="before")
    @classmethod
    def _default_storage_dir(cls, v):
        if v is None or str(v).strip() == "":
            return str(DEFAULT_STORAGE_DIR)
        return str(v)

    @field_validator("EMBEDDING_DIR", mode="before")
    @classmethod
    def _default_embedding_dir(cls, v):
        if v is None or str(v).strip() == "":
            return str(DEFAULT_EMBEDDING_DIR)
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

    @property
    def embedding_path(self) -> Path:
        return Path(self.EMBEDDING_DIR).resolve()

    model_config = SettingsConfigDict(
        env_file=APP_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
