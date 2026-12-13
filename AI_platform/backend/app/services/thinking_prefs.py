"""
D-072：使用者在「模式設定 > 思考模式設定」勾選的「強制使用思考模式」。

- 設定檔：STORAGE_DIR/settings/thinking_models.json（不進版控，#11；不新增資料表），依模型名稱記錄，
  分成雲端（cloud）與自架（self_hosted）兩組：同一個名稱在雲端與自架可能是不同模型。
- 雲端模型只能強制「本來就會思考」的模型（不支援的模型送思考參數會直接錯誤），由 API 檢查。
- 自架模型伺服器常常查不到思考能力（舊版 LM Studio、vLLM、其他 OpenAI 相容伺服器），
  勾選後就當作會思考，送 chat_template_kwargs.enable_thinking=true。
- 讀寫都在 run_in_threadpool 內（#3），寫入先寫暫存檔再換名，避免寫到一半壞檔。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Dict, List

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings

logger = logging.getLogger("app.services.thinking_prefs")

SETTINGS_RELPATH = Path("settings") / "thinking_models.json"
SCOPE_CLOUD = "cloud"
SCOPE_SELF_HOSTED = "self_hosted"
SCOPES = (SCOPE_CLOUD, SCOPE_SELF_HOSTED)
# 每組最多記幾個模型（避免設定檔被灌爆）
MAX_FORCED_PER_SCOPE = 200

_file_lock = threading.Lock()


def _settings_path() -> Path:
    return settings.storage_path / SETTINGS_RELPATH


def _empty() -> Dict[str, List[str]]:
    return {SCOPE_CLOUD: [], SCOPE_SELF_HOSTED: []}


def _parse(data: object) -> Dict[str, List[str]]:
    result = _empty()
    forced = data.get("forced") if isinstance(data, dict) else None
    if not isinstance(forced, dict):
        return result
    for scope in SCOPES:
        items = forced.get(scope)
        if isinstance(items, list):
            seen: List[str] = []
            for item in items:
                if isinstance(item, str) and item.strip() and item.strip() not in seen:
                    seen.append(item.strip())
            result[scope] = seen[:MAX_FORCED_PER_SCOPE]
    return result


def _read_sync() -> Dict[str, List[str]]:
    path = _settings_path()
    with _file_lock:
        if not path.exists():
            return _empty()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("思考設定檔無法讀取，視為沒有強制開啟：%s", type(exc).__name__)
            return _empty()
    return _parse(data)


def _write_sync(scope: str, model: str, force: bool) -> Dict[str, List[str]]:
    path = _settings_path()
    with _file_lock:
        current = _empty()
        if path.exists():
            try:
                current = _parse(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                current = _empty()
        items = [m for m in current[scope] if m != model]
        if force:
            items.append(model)
        current[scope] = items[-MAX_FORCED_PER_SCOPE:]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps({"schema_version": 1, "forced": current}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return current


async def read_forced_thinking() -> Dict[str, List[str]]:
    """回傳 {"cloud": [...], "self_hosted": [...]}。"""
    return await run_in_threadpool(_read_sync)


async def set_forced_thinking(scope: str, model: str, force: bool) -> Dict[str, List[str]]:
    if scope not in SCOPES:
        raise ValueError(f"unknown scope: {scope}")
    return await run_in_threadpool(_write_sync, scope, model.strip(), bool(force))


async def is_thinking_forced(model: str, custom_endpoint: bool) -> bool:
    forced = await read_forced_thinking()
    scope = SCOPE_SELF_HOSTED if custom_endpoint else SCOPE_CLOUD
    return (model or "").strip() in forced[scope]
