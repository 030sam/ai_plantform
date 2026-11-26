import asyncio
from typing import AsyncGenerator, Dict, Any, List, Optional


class FakeProviderError(Exception):
    """FakeProvider 模擬上游例外"""
    def __init__(self, message: str, status_code: int = 500, error_code: str = "SERVER_ERROR", retry_after: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retry_after = retry_after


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
        scenario: str = "normal",  # normal | 429 | mid_error | no_usage | slow
        chunk_delay: float = 0.0,
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        非同步串流模擬生成器 (等同 litellm.acompletion)
        """
        self.call_count += 1
        self.last_messages = messages
        self.is_cancelled = False

        # 1. 結構校驗（模擬供應商嚴格檢查）
        provider = "gemini" if "gemini" in model.lower() else "anthropic"
        self.validate_message_structure(messages, provider=provider)

        # 2. 情境模擬：呼叫前 429 限流
        if scenario == "429":
            raise FakeProviderError(
                "Resource has been exhausted (rate limit reached)",
                status_code=429,
                error_code="RATE_LIMITED",
                retry_after=15
            )

        # 3. 準備模擬文字
        last_prompt = messages[-1].get("content", "")
        if isinstance(last_prompt, list):
            last_prompt = " ".join([b.get("text", "") for b in last_prompt if b.get("type") == "text"])

        response_text = f"【{model} 模擬回應】針對「{last_prompt[:15]}」：本機 Mock 調度成功，系統串流運作正常。"
        chunks = [response_text[i:i + 4] for i in range(0, len(response_text), 4)]

        from app.services.llm import _count_cjk_aware_text_tokens, _extract_message_text

        msg_tokens = sum(_count_cjk_aware_text_tokens(_extract_message_text(m)) + 4 for m in messages)
        input_tokens = max(msg_tokens, 10)
        output_tokens = max(_count_cjk_aware_text_tokens(response_text), 1)

        try:
            for idx, ch in enumerate(chunks):
                if scenario == "mid_error" and idx == len(chunks) // 2:
                    raise FakeProviderError("Stream connection interrupted unexpectedly", status_code=500, error_code="SERVER_ERROR")

                if scenario == "slow":
                    await asyncio.sleep(0.1)
                elif chunk_delay > 0:
                    await asyncio.sleep(chunk_delay)

                is_last = (idx == len(chunks) - 1)
                chunk_data = {
                    "id": f"fake-{self.call_count}-{idx}",
                    "choices": [{
                        "delta": {"content": ch, "role": "assistant"},
                        "finish_reason": "stop" if is_last else None
                    }]
                }

                # 最後一個 chunk 回傳 usage
                if is_last and scenario != "no_usage" and stream_options and stream_options.get("include_usage"):
                    chunk_data["usage"] = {
                        "prompt_tokens": input_tokens,
                        "completion_tokens": output_tokens,
                        "total_tokens": input_tokens + output_tokens
                    }

                yield chunk_data

        except asyncio.CancelledError:
            self.is_cancelled = True
            raise
        finally:
            pass
