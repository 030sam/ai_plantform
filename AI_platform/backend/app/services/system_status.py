"""
D-073：外部相依的就緒檢查（MySQL 資料庫）與「看得懂」的錯誤說明。

MySQL 沒啟動、.env 密碼不對、資料庫或資料表還沒建立時，原本每個 API 都回一個看不懂的 500，
前端只在主控台記錄錯誤，畫面看起來像「對話清單是空的」，使用者不知道哪裡壞了。
這裡把這幾種情況辨識出來，給 main.py 的例外處理（回 503 DATABASE_UNAVAILABLE）與
GET /api/system/status（前端頂端提示列）共用。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("app.services.system_status")

DB_CHECK_TIMEOUT_SECONDS = 5.0

# MySQL／pymysql 錯誤碼 → (reason, 說明, 怎麼修)
_DB_ERRORS: Dict[int, tuple] = {
    2003: (
        "not_running",
        "連不到 MySQL 資料庫（127.0.0.1:3306），MySQL 服務可能沒有啟動",
        "按 Win+R 輸入 services.msc，找到 MySQL 開頭的服務按「啟動」；或執行 setup.bat 選 C 檢查、選 5 安裝／修復 MySQL。"
        "啟動後按「重新檢查」即可，不用重開本系統",
    ),
    2002: None,  # 與 2003 相同（socket 連不到）
    2013: (
        "connection_lost",
        "和 MySQL 資料庫的連線中斷了",
        "請確認 MySQL 服務還在執行（services.msc），再按「重新檢查」；一直發生的話請執行 setup.bat 選 C 檢查",
    ),
    2006: None,  # MySQL server has gone away，與 2013 相同
    1045: (
        "auth_failed",
        "MySQL 拒絕登入：AI_platform\\.env 裡 DATABASE_URL 的帳號或密碼不對",
        "請執行 setup.bat 選 5（會重新設定 ai_platform 帳號並寫回 .env），或選 C 檢查；改完 .env 要重新啟動 start.bat",
    ),
    1049: (
        "db_missing",
        "MySQL 裡還沒有本系統的資料庫",
        "請執行 setup.bat 選 5 建立資料庫，再選 9 建立資料表，然後重新啟動 start.bat",
    ),
    1146: (
        "schema_missing",
        "資料庫裡缺少資料表（可能還沒建立，或程式更新後還沒升級資料表）",
        "請執行 setup.bat 選 9「更新資料表」，然後重新啟動 start.bat",
    ),
    1054: (
        "schema_outdated",
        "資料表欄位和程式版本不一致（程式更新後還沒升級資料表）",
        "請執行 setup.bat 選 9「更新資料表」，然後重新啟動 start.bat",
    ),
}
_DB_ERRORS[2002] = _DB_ERRORS[2003]
_DB_ERRORS[2006] = _DB_ERRORS[2013]


def _mysql_error_code(exc: BaseException) -> Optional[int]:
    """從 SQLAlchemy 包裝的例外（.orig）或 pymysql 例外本身取出 MySQL 錯誤碼。"""
    seen = set()
    cur: Optional[BaseException] = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        for candidate in (getattr(cur, "orig", None), cur):
            args = getattr(candidate, "args", None)
            if args and isinstance(args[0], int):
                return int(args[0])
        cur = cur.__cause__ or cur.__context__
    return None


def describe_db_error(exc: BaseException) -> Optional[Dict[str, Any]]:
    """
    辨識「資料庫沒準備好」類的錯誤，回傳 {reason, message, hint, mysql_code}；
    其他資料庫錯誤（例如寫入衝突、程式錯誤）回傳 None，交給原本的錯誤處理。
    """
    code = _mysql_error_code(exc)
    if code is not None and code in _DB_ERRORS:
        reason, message, hint = _DB_ERRORS[code]
        return {"reason": reason, "message": message, "hint": hint, "mysql_code": code}
    # 沒有錯誤碼、但明顯是連不上（例如 aiomysql 直接丟出 ConnectionRefusedError）
    cur: Optional[BaseException] = exc
    seen = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, (ConnectionRefusedError, ConnectionResetError)):
            reason, message, hint = _DB_ERRORS[2003]
            return {"reason": reason, "message": message, "hint": hint, "mysql_code": None}
        cur = cur.__cause__ or cur.__context__ or getattr(cur, "orig", None)
    return None


async def check_database(db: AsyncSession, timeout: float = DB_CHECK_TIMEOUT_SECONDS) -> Dict[str, Any]:
    """用 SELECT 1 確認資料庫連得上、帳密正確（不讀寫任何資料）。"""
    try:
        await asyncio.wait_for(db.execute(text("SELECT 1")), timeout=timeout)
        return {"ready": True, "reason": None, "message": None, "hint": None}
    except asyncio.TimeoutError:
        return {
            "ready": False,
            "reason": "timeout",
            "message": f"MySQL 資料庫 {int(timeout)} 秒內沒有回應",
            "hint": "請確認 MySQL 服務正常（services.msc），或執行 setup.bat 選 C 檢查，再按「重新檢查」",
        }
    except Exception as exc:  # noqa: BLE001 - 這裡就是要把任何連線錯誤轉成狀態
        info = describe_db_error(exc)
        if info is None:
            logger.warning("資料庫檢查失敗：%s", type(exc).__name__)
            return {
                "ready": False,
                "reason": "unknown",
                "message": "資料庫檢查失敗",
                "hint": "請執行 setup.bat 選 C 檢查；後端視窗會有詳細錯誤",
            }
        return {"ready": False, "reason": info["reason"], "message": info["message"], "hint": info["hint"]}
