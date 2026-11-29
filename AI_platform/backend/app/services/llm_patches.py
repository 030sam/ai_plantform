"""
LiteLLM 執行時期相容性檢查模組（D-032 改寫）

背景：
- D-017 時期鎖定 litellm 1.55.x，該版 Gemini 串流解析有三個問題，本模組曾以 monkeypatch 修補：
  1. 串流中段遇到多行 / 被斷開的 JSON 會拋出 JSONDecodeError。
  2. `chunk.replace("data:", "")` 全文取代，誤刪模型輸出中的 "data:" 文字。
  3. HTTP 200 串流中夾帶的 `{"error": {...}}` 未轉為 VertexAIError。
- D-032 升級至 litellm 1.109.3 後，上游已內建修正：
  1. `handle_valid_json_chunk` 任何時點解析失敗都會切換為累積模式（JSONFragmentAccumulator）。
  2. `strip_sse_data_from_chunk` 只移除行首的 `data:` 前綴。
  3. `ModelResponseIterator._check_streaming_error` 會把串流內錯誤轉為 VertexAIError。
  而且新版 `ModelResponseIterator.__init__` 簽章（新增 logging_obj 等參數）與 `chunk_parser`
  回傳型別（ModelResponseStream）都已改變，舊 monkeypatch 套上去反而會讓串流壞掉。

因此本模組不再修改 LiteLLM，只做「上游修正是否存在」的檢查：
- 偵測到上游修正 → 回傳 True，不做任何事。
- 找不到預期的類別或方法（例如日後升級又改了內部結構）→ 記錄警告並回傳 False，
  絕不拋出例外，讓聊天流程照常進行，由 classify_chat_error 處理實際錯誤。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_checked = False
_upstream_ok = False


def _detect_upstream_fix() -> bool:
    try:
        from litellm.llms.vertex_ai.gemini import (
            vertex_and_google_ai_studio_gemini as gemini_mod,
        )
    except Exception as exc:  # noqa: BLE001 — 任何匯入失敗都只記錄，不中斷聊天
        logger.warning("LiteLLM Gemini 串流模組無法匯入，略過相容性檢查：%s", exc)
        return False

    iterator_cls = getattr(gemini_mod, "ModelResponseIterator", None)
    if iterator_cls is None:
        logger.warning("LiteLLM 找不到 Gemini ModelResponseIterator，內部結構可能已變更（見 D-032）")
        return False

    required = ("_check_streaming_error", "handle_accumulated_json_chunk", "_common_chunk_parsing_logic")
    missing = [name for name in required if not hasattr(iterator_cls, name)]
    if missing:
        logger.warning(
            "LiteLLM Gemini 串流解析缺少預期方法 %s；請確認 requirements.txt 的 litellm 版本（D-032）",
            ", ".join(missing),
        )
        return False
    return True


def apply_gemini_stream_chunk_patch() -> bool:
    """
    保留原函式名稱以維持呼叫端（llm.py）相容。
    回傳 True 表示目前安裝的 LiteLLM 已內建 Gemini 串流修正；False 表示無法確認（僅記錄警告）。
    本函式為冪等，只在第一次呼叫時檢查。
    """
    global _checked, _upstream_ok
    if not _checked:
        _upstream_ok = _detect_upstream_fix()
        _checked = True
    return _upstream_ok
