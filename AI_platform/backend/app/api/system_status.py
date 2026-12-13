"""
D-073：GET /api/system/status —— 一次告訴前端「這台電腦缺了什麼」。

- database：MySQL 連得上嗎（SELECT 1，最多等 5 秒）；連不上時前端頂端顯示提示列與修正方式
- embedding：長文件問答要用的本機 Embedding 模型（只檢查檔案，不載入模型）
- tesseract：掃描檔 OCR 用的 Tesseract（沿用 /api/ocr/status 的 60 秒快取）

只讀取狀態，不修改任何東西；跨站請求照 D-068 規則擋下（不在健康檢查豁免清單）。
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services.embedding import embedding_status
from app.services.ocr import tesseract_status
from app.services.system_status import check_database

router = APIRouter(prefix="/api/system", tags=["System"])


def _brief(status: Dict[str, Any]) -> Dict[str, Any]:
    return {"ready": bool(status.get("ready")), "reason": status.get("reason"), "hint": status.get("hint")}


@router.get("/status")
async def get_system_status(db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    database = await check_database(db)
    embedding = embedding_status()
    try:
        tesseract = _brief(await run_in_threadpool(tesseract_status))
    except Exception:  # noqa: BLE001 - 選用功能，檢查失敗不影響其他狀態
        tesseract = {"ready": False, "reason": "unknown", "hint": None}
    return {
        "database": database,
        "embedding": {**_brief(embedding), "model": embedding.get("model")},
        "tesseract": tesseract,
    }
