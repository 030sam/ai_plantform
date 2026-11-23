from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="純本機 BYOK 多模型 AI 綜合平台後端"
)

# 依硬性規範設定 CORS（僅允許本機前端來源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
        "bind_host": settings.HOST
    }


if __name__ == "__main__":
    import uvicorn
    # 服務只綁定 127.0.0.1
    uvicorn.run("app.main:app", host=settings.HOST, port=settings.PORT, reload=True)
