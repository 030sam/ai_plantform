"""
模型註冊表載入（P-13，2026-11-29）

背景：
- 原本 `MODEL_REGISTRY` 寫死在 `services/llm.py`，每新增一個模型都要改程式。
- 依 `docs/notes/expected-issues.md` E1：每個模型明確寫 LiteLLM 名稱、context window 與最大輸出 Token，
  不依賴 LiteLLM 內建表；查不到的模型才讀 LiteLLM（由 `LLMService.get_model_info` 處理）。
- 本模組比照額度參考檔，改從 `AI_platform/config/model_registry.json` 載入。

與額度參考檔不同：這份資料直接決定送給模型的 max_tokens 與滑動視窗大小，
若靜默載入失敗會讓所有模型改用推測值，因此檔案缺失或格式錯誤時一律拋出 ModelRegistryError，
讓後端啟動時就看到清楚的錯誤訊息，而不是在聊天中途才出現奇怪的截斷。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

REGISTRY_FILENAME = "model_registry.json"
SUPPORTED_SCHEMA_VERSION = 1

# 程式實際使用的欄位；group、note 等說明欄位只供閱讀，載入時不帶入。
_RUNTIME_FIELDS = ("litellm_model", "provider", "context_window", "max_output_tokens", "default_thinking")


class ModelRegistryError(RuntimeError):
    """模型註冊表檔案缺失或格式錯誤。"""


def default_registry_path() -> Path:
    # backend/app/services/model_registry.py → parents[3] = AI_platform
    return Path(__file__).resolve().parents[3] / "config" / REGISTRY_FILENAME


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _non_negative_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


# D-064：內建單價（選填，每百萬 Token 的 USD 價格）。只能填 PO 提供的官方價目，AI 不可自行編造（P1-26 / Q20）。
_PRICE_FIELDS = ("input_price_per_m", "output_price_per_m")
_PRICE_TIER_FIELDS = ("tier_threshold_tokens", "input_price_per_m_above", "output_price_per_m_above")


def _validate_price_fields(entry: Dict[str, Any], where: str) -> None:
    has_base = [entry.get(f) is not None for f in _PRICE_FIELDS]
    if any(has_base) and not all(has_base):
        raise ModelRegistryError(f"{where} 的 input_price_per_m 與 output_price_per_m 必須一起填")
    for field in _PRICE_FIELDS:
        if entry.get(field) is not None and not _non_negative_number(entry.get(field)):
            raise ModelRegistryError(f"{where} 的 {field} 必須是不小於 0 的數字")

    has_tier = [entry.get(f) is not None for f in _PRICE_TIER_FIELDS]
    if any(has_tier):
        if not all(has_tier):
            raise ModelRegistryError(f"{where} 的階梯價三個欄位（{'、'.join(_PRICE_TIER_FIELDS)}）必須一起填")
        if not all(has_base):
            raise ModelRegistryError(f"{where} 填了階梯價就必須同時填基本單價")
        if not _positive_int(entry.get("tier_threshold_tokens")):
            raise ModelRegistryError(f"{where} 的 tier_threshold_tokens 必須是正整數")
        for field in ("input_price_per_m_above", "output_price_per_m_above"):
            if not _non_negative_number(entry.get(field)):
                raise ModelRegistryError(f"{where} 的 {field} 必須是不小於 0 的數字")

    source = entry.get("price_source")
    if all(has_base) and (not isinstance(source, str) or not source.strip()):
        raise ModelRegistryError(f"{where} 填了內建單價就必須寫 price_source（單價來源）")


def _validate_entry(name: str, entry: Any, path: Path) -> Dict[str, Any]:
    where = f"{path} 的模型「{name}」"
    if not isinstance(entry, dict):
        raise ModelRegistryError(f"{where} 必須是物件")

    litellm_model = entry.get("litellm_model")
    if not isinstance(litellm_model, str) or "/" not in litellm_model.strip():
        raise ModelRegistryError(f"{where} 的 litellm_model 必須是含供應商前綴的字串（例如 gemini/{name}）")

    provider = entry.get("provider")
    if not isinstance(provider, str) or not provider.strip():
        raise ModelRegistryError(f"{where} 缺少 provider")

    for field in ("context_window", "max_output_tokens"):
        if not _positive_int(entry.get(field)):
            raise ModelRegistryError(f"{where} 的 {field} 必須是正整數")

    if entry["max_output_tokens"] > entry["context_window"]:
        raise ModelRegistryError(f"{where} 的 max_output_tokens 不可大於 context_window")

    # D-042：supports_vision 為選填布林（視覺模型 OCR 用），不放進執行期欄位，由 load_vision_flags 另外讀取
    if entry.get("supports_vision") is not None and not isinstance(entry.get("supports_vision"), bool):
        raise ModelRegistryError(f"{where} 的 supports_vision 必須是 true 或 false")
    # D-059：supports_thinking 為選填布林（手動覆寫模型能不能思考），不寫就交給 LiteLLM 內附資料判斷
    if entry.get("supports_thinking") is not None and not isinstance(entry.get("supports_thinking"), bool):
        raise ModelRegistryError(f"{where} 的 supports_thinking 必須是 true 或 false")
    _validate_price_fields(entry, where)

    return {
        "litellm_model": litellm_model.strip(),
        "provider": provider.strip(),
        "context_window": entry["context_window"],
        "max_output_tokens": entry["max_output_tokens"],
        "default_thinking": entry.get("default_thinking"),
    }


def load_model_registry(path: Optional[str | Path] = None) -> Dict[str, Dict[str, Any]]:
    """
    讀取並驗證模型註冊表，回傳 {顯示名稱: {litellm_model, provider, context_window, max_output_tokens, default_thinking}}。
    檔案缺失、JSON 損毀或欄位不合法時拋出 ModelRegistryError（訊息包含檔案路徑與哪個模型出錯）。
    """
    file_path = Path(path) if path else default_registry_path()
    if not file_path.exists():
        raise ModelRegistryError(f"找不到模型註冊表：{file_path}（P-13，請確認 AI_platform/config/{REGISTRY_FILENAME} 存在）")

    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelRegistryError(f"模型註冊表無法解析：{file_path}：{exc}") from exc

    if not isinstance(data, dict):
        raise ModelRegistryError(f"模型註冊表最外層必須是物件：{file_path}")

    version = data.get("schema_version")
    if version != SUPPORTED_SCHEMA_VERSION:
        raise ModelRegistryError(
            f"模型註冊表 schema_version={version!r} 不支援（目前只支援 {SUPPORTED_SCHEMA_VERSION}）：{file_path}"
        )

    models = data.get("models")
    if not isinstance(models, dict) or not models:
        raise ModelRegistryError(f"模型註冊表的 models 必須是非空物件：{file_path}")

    registry: Dict[str, Dict[str, Any]] = {}
    for name, entry in models.items():
        if not isinstance(name, str) or not name.strip():
            raise ModelRegistryError(f"模型註冊表有空白的模型名稱：{file_path}")
        registry[name] = _validate_entry(name, entry, file_path)
    return registry


def load_vision_flags(path: Optional[str | Path] = None) -> Dict[str, bool]:
    """
    D-042：讀取各模型的 supports_vision（未寫則為 False），供視覺模型 OCR 篩選可看圖的模型。
    格式錯誤時與 load_model_registry 一樣拋出 ModelRegistryError。
    """
    file_path = Path(path) if path else default_registry_path()
    registry = load_model_registry(file_path)  # 先完整驗證
    data = json.loads(file_path.read_text(encoding="utf-8"))
    models = data.get("models") or {}
    return {name: bool((models.get(name) or {}).get("supports_vision", False)) for name in registry}


def load_thinking_flags(path: Optional[str | Path] = None) -> Dict[str, bool]:
    """
    D-059：讀取有寫 supports_thinking 的模型（沒寫的模型不會出現在結果裡，交給 LiteLLM 判斷）。
    格式錯誤時與 load_model_registry 一樣拋出 ModelRegistryError。
    """
    file_path = Path(path) if path else default_registry_path()
    registry = load_model_registry(file_path)  # 先完整驗證
    data = json.loads(file_path.read_text(encoding="utf-8"))
    models = data.get("models") or {}
    result: Dict[str, bool] = {}
    for name in registry:
        value = (models.get(name) or {}).get("supports_thinking")
        if isinstance(value, bool):
            result[name] = value
    return result


def load_price_overrides(path: Optional[str | Path] = None) -> Dict[str, Dict[str, Any]]:
    """
    D-064：讀取有寫內建單價的模型（沒寫的模型不會出現在結果裡，交給 LiteLLM 內建價格表）。
    回傳 {顯示名稱: {input_price_per_m, output_price_per_m, tiers, source_note}}，tiers 格式與 usage.resolve_model_pricing 相同。
    格式錯誤時與 load_model_registry 一樣拋出 ModelRegistryError。
    """
    file_path = Path(path) if path else default_registry_path()
    registry = load_model_registry(file_path)  # 先完整驗證（含單價欄位）
    data = json.loads(file_path.read_text(encoding="utf-8"))
    models = data.get("models") or {}
    result: Dict[str, Dict[str, Any]] = {}
    for name in registry:
        entry = models.get(name) or {}
        if entry.get("input_price_per_m") is None:
            continue
        tiers = []
        if entry.get("tier_threshold_tokens") is not None:
            tiers.append({
                "threshold_tokens": int(entry["tier_threshold_tokens"]),
                "input_price_per_m": float(entry["input_price_per_m_above"]),
                "output_price_per_m": float(entry["output_price_per_m_above"]),
            })
        result[name] = {
            "input_price_per_m": float(entry["input_price_per_m"]),
            "output_price_per_m": float(entry["output_price_per_m"]),
            "tiers": tiers,
            "source_note": str(entry["price_source"]).strip(),
        }
    return result
