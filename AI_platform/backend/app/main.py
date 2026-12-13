import asyncio
from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import (
    OriginGuardMiddleware,
    SecurityHeadersMiddleware,
    validation_exception_handler,
)
from app.models.messages import Message
from app.api.keys import router as keys_router
from app.api.conversations import router as convs_router
from app.api.chat import router as chat_router
from app.api.dashboard import router as dashboard_router
from app.api.modes import router as modes_router
from app.api.models import router as models_router
from app.api.pricing import router as pricing_router
from app.api.attachments import router as attachments_router
from app.api.pdf_run import router as pdf_run_router
from app.api.ocr import router as ocr_router
from app.api.vision_models import router as vision_models_router
from app.api.thinking_models import router as thinking_models_router
from app.api.quick_replies import router as quick_replies_router
from app.api.message_actions import router as message_actions_router
from app.api.image_generation import router as image_generation_router
from app.api.web_search import router as web_search_router
from app.api.system_status import router as system_status_router
from app.services.llm import litellm_offline_status
from app.services.embedding import embedding_status
from app.services.stream_finalizer import wait_running_finalizers
from app.services.system_status import describe_db_error

logger = logging.getLogger("app.main")


async def cleanup_stale_streaming_messages(session_factory=None) -> int:
    """P-04：啟動時將非預期終止遺留的 status='streaming' 訊息轉標為 'aborted'。"""
    # P-21：於呼叫時才解析預設 session factory，讓測試可以統一替換 app.main.AsyncSessionLocal
    factory = session_factory or AsyncSessionLocal
    async with factory() as session:
        stmt = (
            update(Message)
            .where(Message.status == "streaming")
            .values(status="aborted")
        )
        res = await session.execute(stmt)
        await session.commit()
        return int(getattr(res, "rowcount", 0) or 0)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    status = litellm_offline_status()
    logger.warning(
        "LiteLLM %s：%s",
        status.get("litellm_version") or "未知版本",
        status["message"],
    )
    try:
        cleaned = await cleanup_stale_streaming_messages()
        if cleaned > 0:
            logger.info("已將 %d 則遺留的 streaming 訊息標記為 aborted", cleaned)
    except Exception as exc:
        logger.warning("啟動清理 streaming 訊息時略過錯誤：%s", exc)
    yield
    # D-054：關閉前讓還在寫入最終狀態的收尾跑完（最多等 5 秒），避免回覆停在 streaming
    try:
        await asyncio.wait_for(wait_running_finalizers(), timeout=5)
    except Exception as exc:
        logger.warning("關閉時等待回覆收尾略過：%s", exc)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="純本機 BYOK 多模型 AI 綜合平台後端",
    lifespan=lifespan,
    # D-070：Swagger／ReDoc 頁面會載入 CDN 上的外部程式，預設關閉（.env 設 API_DOCS_ENABLED=true 才開）。
    # /openapi.json 一起關：沒有其他地方用到，而且目前的 FastAPI 0.115＋pydantic 2.12 產生它時會出錯（PO 2026-12-12 測試發現）
    docs_url="/docs" if settings.API_DOCS_ENABLED else None,
    redoc_url="/redoc" if settings.API_DOCS_ENABLED else None,
    openapi_url="/openapi.json" if settings.API_DOCS_ENABLED else None,
)

# D-055（掃描 L1）：只接受 Host 是本機名稱的請求（防 DNS rebinding）；清單在 TRUSTED_HOSTS
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts_list)

# D-067：擋其他網站在使用者瀏覽器裡偷送的寫入請求（CSRF）：寫入請求的 Origin 必須是本機介面
app.add_middleware(OriginGuardMiddleware)

# D-067：每個回應加安全標頭（nosniff、禁止被嵌入、不帶 Referer、/api/ 不快取）
app.add_middleware(SecurityHeadersMiddleware)

# 依硬性規範設定 CORS（僅允許本機前端來源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# D-067：422 驗證錯誤不回傳使用者送來的原始值（避免明文金鑰出現在錯誤回應，#6）
app.add_exception_handler(RequestValidationError, validation_exception_handler)


async def database_unavailable_handler(request: Request, exc: DBAPIError):
    """
    D-073：MySQL 沒啟動、密碼不對、資料庫或資料表沒建立時，回 503 DATABASE_UNAVAILABLE 與修正方式，
    而不是看不懂的 500（前端會顯示在頂端提示列）。其他資料庫錯誤照原本方式處理。
    """
    info = describe_db_error(exc)
    if info is None:
        raise exc
    logger.warning("資料庫無法使用（%s）：%s %s", info["reason"], request.method, request.url.path)
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "error": {
                    "code": "DATABASE_UNAVAILABLE",
                    "message": f"{info['message']}。{info['hint']}",
                    "details": {"reason": info["reason"], "hint": info["hint"]},
                }
            }
        },
    )


app.add_exception_handler(DBAPIError, database_unavailable_handler)

# 註冊路由
app.include_router(keys_router)
app.include_router(convs_router)
app.include_router(chat_router)
app.include_router(dashboard_router)
app.include_router(modes_router)
app.include_router(models_router)
app.include_router(pricing_router)
app.include_router(attachments_router)
app.include_router(pdf_run_router)
app.include_router(ocr_router)
app.include_router(vision_models_router)
app.include_router(thinking_models_router)
app.include_router(quick_replies_router)
app.include_router(message_actions_router)
app.include_router(image_generation_router)
app.include_router(web_search_router)
app.include_router(system_status_router)


@app.get("/api/health", tags=["Health"])
async def health_check():
    """
    健康檢查端點：回傳系統狀態與當前 LLM 模式
    """
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "llm_mode": settings.LLM_MODE,
        "bind_host": settings.HOST,
        # D-034：LiteLLM 離線模式狀態（介面頂端顯示「離線模式」標示）
        "litellm": litellm_offline_status(),
        # P3-01：本地 Embedding 就緒狀態（不載入模型，只檢查套件與模型檔）
        "embedding": embedding_status(),
    }


if __name__ == "__main__":
    import uvicorn
    # 服務只綁定 127.0.0.1
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
