"""
模型看圖能力判斷（第三階段第二批模組 D，P3-21，D-046）

判斷順序：
1. 自架端點（LM Studio、Ollama 等，base_url 不是 Google／Anthropic 官方網域）：系統無法得知模型能不能看圖，
   一律依使用者勾選（storage/settings/vision_models.json，依模型名稱記錄），沒勾就是不支援（D-045 第 4 點）。
2. 雲端模型：model_registry.json 的 supports_vision → LiteLLM 內附資料 → 查不到一律視為不支援
   （與視覺模型 OCR 的 app.services.ocr.model_supports_vision 相同規則）。

使用者設定檔放在 STORAGE_DIR 底下（不進版控，#11），不新增資料表；讀寫都在 run_in_threadpool 內（#3）。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi.concurrency import run_in_threadpool

from app.core.config import settings

logger = logging.getLogger("app.services.vision")

SETTINGS_RELPATH = Path("settings") / "vision_models.json"
MAX_MODEL_NAME_LENGTH = 255

_file_lock = threading.Lock()


def is_custom_endpoint(base_url: Optional[str]) -> bool:
    """與 LLMService.get_model_info 相同的自架端點判斷。"""
    clean = (base_url or "").strip().lower()
    return bool(
        clean
        and "generativelanguage.googleapis.com" not in clean
        and "api.anthropic.com" not in clean
    )


def _settings_path() -> Path:
    return settings.storage_path / SETTINGS_RELPATH


def _read_user_flags_sync() -> Dict[str, bool]:
    path = _settings_path()
    with _file_lock:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("看圖設定檔無法讀取，視為全部未勾選：%s", type(exc).__name__)
            return {}
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, dict):
        return {}
    return {str(k): bool(v) for k, v in models.items() if isinstance(k, str)}


def _write_user_flag_sync(model: str, supports_vision: bool) -> Dict[str, bool]:
    path = _settings_path()
    with _file_lock:
        current: Dict[str, bool] = {}
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("models"), dict):
                    current = {str(k): bool(v) for k, v in data["models"].items()}
            except (OSError, ValueError):
                current = {}
        if supports_vision:
            current[model] = True
        else:
            current.pop(model, None)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps({"schema_version": 1, "models": current}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return current


async def read_user_vision_flags() -> Dict[str, bool]:
    return await run_in_threadpool(_read_user_flags_sync)


async def set_user_vision_flag(model: str, supports_vision: bool) -> Dict[str, bool]:
    return await run_in_threadpool(_write_user_flag_sync, model, supports_vision)


def _cloud_supports_vision(model_name: str, base_url: Optional[str]) -> Dict[str, Any]:
    """雲端模型：註冊表 → LiteLLM → 不支援。回傳 {supports_vision, source}。"""
    try:
        from app.services.model_registry import load_vision_flags

        flags = load_vision_flags()
        if model_name in flags:
            return {"supports_vision": bool(flags[model_name]), "source": "registry"}
    except Exception:
        return {"supports_vision": False, "source": "unknown"}

    try:
        import litellm
        from app.services.llm import LLMService

        litellm_model = LLMService().get_model_info(model_name, base_url=base_url).get("litellm_model") or model_name
        if bool(litellm.supports_vision(model=litellm_model)):
            return {"supports_vision": True, "source": "litellm"}
        return {"supports_vision": False, "source": "litellm"}
    except Exception:
        return {"supports_vision": False, "source": "unknown"}


async def resolve_vision_support(model_name: str, base_url: Optional[str] = None) -> Dict[str, Any]:
    """
    回傳 {supports_vision: bool, source: registry|litellm|user|unknown, custom_endpoint: bool}。
    source=user 表示依使用者勾選（只適用自架端點）。
    """
    model = (model_name or "").strip()
    if is_custom_endpoint(base_url):
        flags = await read_user_vision_flags()
        return {"supports_vision": bool(flags.get(model, False)), "source": "user", "custom_endpoint": True}
    result = await run_in_threadpool(_cloud_supports_vision, model, base_url)
    return {**result, "custom_endpoint": False}
