from unittest.mock import patch

from app.api.chat import resolve_usage_tokens
from app.core.config import settings
from app.services.context_window import ContextWindowService
from app.services.llm import LLMService, _count_cjk_aware_text_tokens


def test_estimate_tokens_uses_litellm_counter_despite_local_cost_map(monkeypatch):
    """即使設定 LITELLM_LOCAL_MODEL_COST_MAP=True，live 與 mock 模式均須使用 litellm.token_counter 而非 // 4。"""
    monkeypatch.setenv("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    svc = LLMService()
    sample = "你好，請幫我用繁體中文分析這段資料庫遷移與額度計算的程式碼，謝謝！"
    msgs = [{"role": "user", "content": sample}]

    monkeypatch.setattr(settings, "LLM_MODE", "live")
    live_tokens = svc.estimate_tokens("gemini-3.5-flash-lite", msgs)
    # 若誤走 len // 4，33 字只會算出 8；使用真實分詞器應顯著高於 // 4
    assert live_tokens > len(sample) // 4
    assert live_tokens >= 30

    monkeypatch.setattr(settings, "LLM_MODE", "mock")
    mock_tokens = svc.estimate_tokens("claude-sonnet-5-5", msgs)
    assert mock_tokens == live_tokens


def test_cjk_fallback_when_litellm_token_counter_fails():
    """若 litellm.token_counter 發生例外，退回 CJK 感知估算亦不得使用低估的 len // 4。"""
    svc = LLMService()
    sample = "請協助整理這份資料庫備份與還原操作流程說明"
    msgs = [{"role": "user", "content": sample}]

    with patch("litellm.token_counter", side_effect=RuntimeError("tokenizer unavailable")):
        est = svc.estimate_tokens("gemini-3.5-flash-lite", msgs)
        text_est = svc.estimate_text_tokens("gemini-3.5-flash-lite", sample)

    assert text_est == _count_cjk_aware_text_tokens(sample)
    assert text_est > len(sample) // 4
    assert est >= text_est


def test_sliding_window_trims_chinese_history_using_accurate_tokens(monkeypatch):
    """確認中文長對話會依實際分詞 Token 裁切，不會因 // 4 低估而保留過多歷史。"""
    svc = LLMService()
    cw = ContextWindowService(llm_service=svc)

    # 強制使用較小視窗模擬裁切邊界
    monkeypatch.setattr(cw, "get_token_limit", lambda _model: 90)
    turn_text = "這是一段用來測試中文滑動視窗裁剪邊界的範例訊息內容。"  # 26 字 -> 實際 > 35 tokens，若用 //4 僅 6 tokens
    msgs = [
        {"role": "user", "content": f"1:{turn_text}"},
        {"role": "assistant", "content": f"2:{turn_text}"},
        {"role": "user", "content": f"3:{turn_text}"},
    ]
    trimmed = cw.apply_sliding_window(msgs, model_name="gemini-3.5-flash-lite")
    # 90 tokens 預算最多僅夠保留最新 1~2 則，不可能 3 則全留（若 //4 會誤留全部 3 則）
    assert len(trimmed) < len(msgs)
    assert trimmed[-1]["content"] == f"3:{turn_text}"


def test_resolve_usage_tokens_uses_estimator_when_usage_missing():
    """chat.py 在無上游 usage 或中斷時應使用 LLMService 分詞估算，而非 len // 4。"""
    svc = LLMService()
    user_text = "請幫我檢查限流與單價估算邏輯是否正確"
    reply_text = "已完成檢查，目前單價與限流計算皆依規定處理。"
    normalized = [{"role": "user", "content": user_text}]

    in_tok, out_tok, is_est = resolve_usage_tokens(
        llm_service=svc,
        model_name="gemini-3.5-flash-lite",
        normalized_messages=normalized,
        accumulated_text=reply_text,
        final_usage=None,
    )
    assert is_est is True
    assert in_tok > len(user_text) // 4
    assert out_tok > len(reply_text) // 4
