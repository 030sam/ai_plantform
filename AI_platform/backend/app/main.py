from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.keys import router as keys_router
from app.api.conversations import router as convs_router
from app.api.chat import router as chat_router
from app.api.dashboard import router as dashboard_router
from app.api.modes import router as modes_router

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="純本機 BYOK 多模型 AI 綜合平台後端"
)

# 依硬性規範設定 CORS（僅允許本機前端來源）
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 註冊路由
app.include_router(keys_router)
app.include_router(convs_router)
app.include_router(chat_router)
app.include_router(dashboard_router)
app.include_router(modes_router)


@app.on_event("startup")
async def startup_db_check():
    """
    伺服器啟動時檢查資料庫結構完整性 (例如 D-013 / P1-24 之 tier 欄位熱遷移)
    """
    try:
        from app.core.database import engine
        from sqlalchemy import text
        async with engine.begin() as conn:
            res = await conn.execute(text("SHOW TABLES LIKE 'rate_limit_profiles';"))
            if res.scalar():
                cols_res = await conn.execute(text("DESCRIBE rate_limit_profiles;"))
                cols = [r[0] for r in cols_res.fetchall()]
                if "tier" not in cols:
                    await conn.execute(text("ALTER TABLE rate_limit_profiles ADD COLUMN tier VARCHAR(16) NOT NULL DEFAULT 'free' AFTER tpm_counts;"))

            conv_res = await conn.execute(text("SHOW TABLES LIKE 'conversations';"))
            if conv_res.scalar():
                conv_cols_res = await conn.execute(text("DESCRIBE conversations;"))
                conv_cols = [r[0] for r in conv_cols_res.fetchall()]
                if "is_pinned" not in conv_cols:
                    await conn.execute(text("ALTER TABLE conversations ADD COLUMN is_pinned TINYINT(1) NOT NULL DEFAULT 0 AFTER mode_id;"))
    except Exception:
        pass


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
