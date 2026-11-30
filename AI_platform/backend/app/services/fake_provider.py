import asyncio
import re
from typing import AsyncGenerator, Dict, Any, List, Optional


class FakeProviderError(Exception):
    """FakeProvider 模擬上游例外"""
    def __init__(self, message: str, status_code: int = 500, error_code: str = "SERVER_ERROR", retry_after: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retry_after = retry_after


_CHUNK_ATTR_RE = re.compile(r'<document_content[^>]*\bchunk="(\d+)/(\d+)"[^>]*?(?:\bpages="([^"]*)")?[^>]*>', re.IGNORECASE)
_CHUNK_MARKER_RE = re.compile(r'\[CHUNK_(\d+)\]')


class FakeProvider:
    """
    FakeProvider (模擬上游供應商)
    負責支援 Mock 模式與單元測試，模擬 Gemini 與 Anthropic 的真實 API 行為與各類異常情境。
    嚴禁在測試中呼叫真實外網 API。
    """
    def __init__(self):
        self.call_count: int = 0
        self.is_cancelled: bool = False
        self.last_messages: List[Dict[str, Any]] = []
        self.calls: List[Dict[str, Any]] = []
        # 可程式控制第 k 次呼叫行為：{call_index: {"scenario": ..., "chunk_delay": ..., "error": FakeProviderError(...)}}
        self.call_behaviors: Dict[int, Dict[str, Any]] = {}
        self.fail_on_call: Optional[int] = None
        self.fail_error: Optional[FakeProviderError] = None
        self.default_chunk_delay: float = 0.0

    def reset(self):
        """重設呼叫紀錄與可程式控制規則"""
        self.call_count = 0
        self.is_cancelled = False
        self.last_messages = []
        self.calls = []
        self.call_behaviors = {}
        self.fail_on_call = None
        self.fail_error = None
        self.default_chunk_delay = 0.0

    def set_fail_on_call(
        self,
        call_index: int,
        status_code: int = 429,
        error_code: str = "RATE_LIMITED",
        message: Optional[str] = None,
        retry_after: Optional[int] = 15,
    ):
        """設定第 call_index 次呼叫（1-indexed）時失敗並拋出 FakeProviderError"""
        err = FakeProviderError(
            message or f"Simulated upstream error ({error_code}) on call {call_index}",
            status_code=status_code,
            error_code=error_code,
            retry_after=retry_after,
        )
        self.call_behaviors.setdefault(call_index, {})["error"] = err

    def configure_call_behavior(
        self,
        call_index: int,
        scenario: Optional[str] = None,
        chunk_delay: Optional[float] = None,
        error: Optional[FakeProviderError] = None,
    ):
        """針對第 call_index 次呼叫（1-indexed）設定情境、延遲或例外"""
        entry = self.call_behaviors.setdefault(call_index, {})
        if scenario is not None:
            entry["scenario"] = scenario
        if chunk_delay is not None:
            entry["chunk_delay"] = chunk_delay
        if error is not None:
            entry["error"] = error

    def _build_mock_response_text(self, model: str, messages: List[Dict[str, Any]]) -> str:
        """
        依輸入訊息產生可預測模擬輸出：
        - 若含 <document_content ... chunk="i/N">，回傳含 [CHUNK_i] 標記，供測試驗證每塊摘要皆納入 Reduce 或依序輸出。
        - 若含 <chunk_summaries>，保留所有輸入中的 [CHUNK_i] 標記（支援多層 Reduce 驗證）。
        """
        from app.services.llm import _extract_message_text

        combined_user_text = "\n".join(
            _extract_message_text(m) for m in messages if m.get("role") == "user"
        )

        # D-047：情境式快捷欄的建議請求，回傳固定的 JSON（包在 ```json 內，順便驗證解析）
        from app.services.quick_replies import QUICK_REPLY_MARKER

        if QUICK_REPLY_MARKER in combined_user_text:
            return (
                "```json\n"
                '[{"label": "舉個例子", "prompt": "請針對剛才的回答舉一個具體例子。"}, '
                '{"label": "整理重點", "prompt": "請把剛才的回答整理成三點重點。"}, '
                '{"label": "再簡單一點", "prompt": "請用更簡單的方式再解釋一次。"}]\n'
                "```"
            )

        # D-042：視覺模型 OCR（每頁一次呼叫），回傳固定的模擬辨識文字（足以通過掃描檔門檻）
        ocr_match = re.search(r'<ocr_page page="(\d+)"', combined_user_text)
        if ocr_match:
            n = ocr_match.group(1)
            return (
                f"[OCR_PAGE_{n}] 模擬 OCR 辨識文字（第 {n} 頁）：這是測試用掃描頁面的內容，包含標題、段落與數字"
                "二〇二六年十一月二十九日。本頁共有三段文字，用來驗證 OCR 之後可以進行摘要與問答。"
            )

        # Reduce / 多層 Reduce：保留所有 [CHUNK_i] 標記
        if "<chunk_summaries" in combined_user_text:
            markers = []
            seen = set()
            for m in _CHUNK_MARKER_RE.findall(combined_user_text):
                tag = f"[CHUNK_{m}]"
                if tag not in seen:
                    seen.add(tag)
                    markers.append(tag)
            marker_str = " ".join(markers) if markers else "[REDUCE_EMPTY]"
            return f"【{model} Reduce 整合摘要】已整合片段：{marker_str}。總覽與重點條列完成。"

        # Map / Map-only 單塊處理：產出可預測分塊標記 [CHUNK_i]
        chunk_match = _CHUNK_ATTR_RE.search(combined_user_text)
        if chunk_match:
            idx, total, pages = chunk_match.group(1), chunk_match.group(2), chunk_match.group(3) or "1"
            return f"[CHUNK_{idx}] 【{model} 分塊處理 {idx}/{total}（頁 {pages}）】本塊已完成分析與重點整理。"

        last_prompt = _extract_message_text(messages[-1]) if messages else ""
        # D-046：本次訊息附圖時，回應帶 [IMAGES_n] 標記，供測試確認圖片確實送出（不解讀圖片內容）
        last_content = messages[-1].get("content") if messages else None
        image_count = 0
        if isinstance(last_content, list):
            image_count = sum(1 for part in last_content if isinstance(part, dict) and part.get("type") == "image_url")
        if image_count:
            return f"[IMAGES_{image_count}] 【{model} 模擬回應】已收到 {image_count} 張圖片與文字「{last_prompt[:15]}」：本機 Mock 調度成功。"
        return f"【{model} 模擬回應】針對「{last_prompt[:15]}」：本機 Mock 調度成功，系統串流運作正常。"

    def validate_message_structure(self, messages: List[Dict[str, Any]], provider: str = "gemini"):
        """
        驗證訊息結構。若結構不合規範（例如連續同角色、缺少 user 訊息、結尾非 user），
        模擬真實供應商回傳 400 錯誤，用以檢驗 MessageNormalizer 的有效性。
        """
        if not messages:
            raise FakeProviderError("Messages cannot be empty", status_code=400, error_code="INVALID_REQUEST")

        # 檢查第一則非 system 必須是 user
        non_system = [m for m in messages if m.get("role") != "system"]
        if not non_system or non_system[0].get("role") != "user":
            raise FakeProviderError("First message must be from user role", status_code=400, error_code="INVALID_REQUEST")

        # 檢查最後一則必須是 user
        if non_system[-1].get("role") != "user":
            raise FakeProviderError("Last message must be from user role", status_code=400, error_code="INVALID_REQUEST")

        # 檢查是否有相鄰且角色相同的訊息 (未被 Normalizer 合併)
        for i in range(1, len(messages)):
            if messages[i].get("role") == messages[i - 1].get("role"):
                raise FakeProviderError(
                    f"Consecutive messages with same role '{messages[i].get('role')}' detected",
                    status_code=400,
                    error_code="INVALID_REQUEST"
                )

    async def acompletion(
        self,
        model: str,
        messages: List[Dict[str, Any]],
        api_key: str,
        stream: bool = True,
        stream_options: Optional[Dict[str, Any]] = None,
        scenario: str = "normal",  # normal | 429 | mid_error | no_usage | slow | 429_on_<k> | fail_on_<k> | slow_on_<k>
        chunk_delay: float = 0.0,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        非同步串流模擬生成器 (等同 litellm.acompletion)
        """
        self.call_count += 1
        current_call = self.call_count
        self.last_messages = messages
        self.is_cancelled = False
        self.calls.append({
            "call_index": current_call,
            "model": model,
            "messages": messages,
            "scenario": scenario,
        })

        # 1. 結構校驗（模擬供應商嚴格檢查）
        provider = "gemini" if "gemini" in model.lower() else "anthropic"
        self.validate_message_structure(messages, provider=provider)

        # 解析第 k 次呼叫動態行為
        behavior = self.call_behaviors.get(current_call, {})
        effective_scenario = behavior.get("scenario", scenario)
        effective_delay = behavior.get("chunk_delay", chunk_delay or self.default_chunk_delay)

        # 支援情境字串格式：429_on_3 / fail_on_2 / slow_on_3
        m_429 = re.fullmatch(r"429_on_(\d+)", str(effective_scenario))
        m_fail = re.fullmatch(r"fail_on_(\d+)", str(effective_scenario))
        m_slow = re.fullmatch(r"slow_on_(\d+)", str(effective_scenario))
        if m_429 and int(m_429.group(1)) == current_call:
            effective_scenario = "429"
        elif m_fail and int(m_fail.group(1)) == current_call:
            effective_scenario = "server_error"
        elif m_slow and int(m_slow.group(1)) == current_call:
            effective_scenario = "slow"

        # 2. 情境模擬：可程式設定失敗或 429 限流
        if behavior.get("error") is not None:
            raise behavior["error"]
        if self.fail_on_call is not None and current_call == self.fail_on_call:
            raise (
                self.fail_error
                or FakeProviderError(
                    f"Resource has been exhausted on call {current_call}",
                    status_code=429,
                    error_code="RATE_LIMITED",
                    retry_after=15,
                )
            )
        if effective_scenario == "429":
            raise FakeProviderError(
                "Resource has been exhausted (rate limit reached)",
                status_code=429,
                error_code="RATE_LIMITED",
                retry_after=15
            )
        if effective_scenario == "server_error":
            raise FakeProviderError(
                "Simulated upstream server error",
                status_code=500,
                error_code="SERVER_ERROR",
            )

        # 3. 準備模擬文字
        if effective_scenario == "hang":
            # 模擬上游卡住無任何回應，直到被斷線取消（P-03 測試專用）
            try:
                await asyncio.sleep(effective_delay if effective_delay > 0 else 30.0)
            except (asyncio.CancelledError, GeneratorExit):
                self.is_cancelled = True
                raise

        response_text = self._build_mock_response_text(model, messages)
        chunks = [response_text[i:i + 4] for i in range(0, len(response_text), 4)]

        from app.services.llm import _count_cjk_aware_text_tokens, _extract_message_text

        msg_tokens = sum(_count_cjk_aware_text_tokens(_extract_message_text(m)) + 4 for m in messages)
        input_tokens = max(msg_tokens, 10)
        output_tokens = max(_count_cjk_aware_text_tokens(response_text), 1)

        try:
            for idx, ch in enumerate(chunks):
                if effective_scenario == "mid_error" and idx == len(chunks) // 2:
                    raise FakeProviderError("Stream connection interrupted unexpectedly", status_code=500, error_code="SERVER_ERROR")

                if effective_scenario == "slow":
                    await asyncio.sleep(effective_delay if effective_delay > 0 else 0.1)
                elif effective_delay > 0:
                    await asyncio.sleep(effective_delay)

                is_last = (idx == len(chunks) - 1)
                chunk_data = {
                    "id": f"fake-{current_call}-{idx}",
                    "choices": [{
                        "delta": {"content": ch, "role": "assistant"},
                        "finish_reason": "stop" if is_last else None
                    }]
                }

                # 最後一個 chunk 回傳 usage
                if is_last and effective_scenario != "no_usage" and stream_options and stream_options.get("include_usage"):
                    chunk_data["usage"] = {
                        "prompt_tokens": input_tokens,
                        "completion_tokens": output_tokens,
                        "total_tokens": input_tokens + output_tokens
                    }

                yield chunk_data

        except (asyncio.CancelledError, GeneratorExit):
            self.is_cancelled = True
            raise
        finally:
            pass
