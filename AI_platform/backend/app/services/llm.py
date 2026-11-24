import os
from typing import AsyncGenerator, Dict, Any, List, Optional

# 依 expected-issues.md E1：停用遠端 GitHub 價格表，使用本機備援，避免連線逾時或阻塞
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from app.core.config import settings
from app.services.fake_provider import FakeProvider

# 模型註冊表 (依 D-002 與 expected-issues.md E1：不依賴 LiteLLM 內建表)
MODEL_REGISTRY: Dict[str, Dict[str, Any]] = {
    # Google Gemini 核心系列 (官方主力支援最多 6 款)
    "gemini-2.5-pro": {
        "litellm_model": "gemini/gemini-2.5-pro",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-2.5-flash": {
        "litellm_model": "gemini/gemini-2.5-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-2.0-flash": {
        "litellm_model": "gemini/gemini-2.0-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-2.0-flash-lite": {
        "litellm_model": "gemini/gemini-2.0-flash-lite",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-1.5-pro": {
        "litellm_model": "gemini/gemini-1.5-pro",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-1.5-flash": {
        "litellm_model": "gemini/gemini-1.5-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-3.5-flash-lite": {
        "litellm_model": "gemini/gemini-3.5-flash-lite",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # Anthropic Claude 系列
    "claude-3-7-sonnet": {
        "litellm_model": "anthropic/claude-3-7-sonnet-20250219",
        "provider": "anthropic",
        "context_window": 200000,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "claude-3-5-sonnet": {
        "litellm_model": "anthropic/claude-3-5-sonnet-20241022",
        "provider": "anthropic",
        "context_window": 200000,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "claude-3-5-haiku": {
        "litellm_model": "anthropic/claude-3-5-haiku-20241022",
        "provider": "anthropic",
        "context_window": 200000,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "claude-3-opus": {
        "litellm_model": "anthropic/claude-3-opus-20240229",
        "provider": "anthropic",
        "context_window": 200000,
        "max_output_tokens": 4096,
        "default_thinking": None,
    },
    "claude-sonnet-5-5": {
        "litellm_model": "anthropic/claude-sonnet-5-5",
        "provider": "anthropic",
        "context_window": 200000,
        "max_output_tokens": 8192,
        "default_thinking": None,
    }
}


class LLMService:
    """
    LLM 服務調度層
    硬性規範：
    1. 禁止 os.environ 傳遞 API Key，一律 api_key= 參數傳入 (規範 #1)
    2. 一律用非同步 acompletion (規範 #2)
    3. num_retries=0 (不自動重試 429，規範 #16)
    4. LLM_MODE=mock 時走 FakeProvider，live 模式在非受控環境嚴禁執行 (規範 #14)
    5. 預設只傳最少必要參數 (E6)
    """
    def __init__(self, fake_provider: Optional[FakeProvider] = None):
        self.fake_provider = fake_provider or FakeProvider()

    def get_model_info(self, model_name: str) -> Dict[str, Any]:
        if model_name in MODEL_REGISTRY:
            return MODEL_REGISTRY[model_name]
        # 通用 fallback
        return {
            "litellm_model": model_name,
            "provider": "unknown",
            "context_window": 8000,
            "max_output_tokens": 4096,
        }

    def estimate_tokens(self, model_name: str, messages: List[Dict[str, Any]]) -> int:
        """預估 Token 數 (使用 litellm.token_counter 或保守長度推算)"""
        if settings.LLM_MODE == "mock" or os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True":
            text_len = sum(len(str(m.get("content", ""))) for m in messages)
            return max(text_len // 4, 1)
        try:
            import litellm
            return litellm.token_counter(model=model_name, messages=messages)
        except Exception:
            # 查無價格或模型時之退回估算
            text_len = sum(len(str(m.get("content", ""))) for m in messages)
            return max(text_len // 4, 1)

    async def stream_chat(
        self,
        model_name: str,
        messages: List[Dict[str, Any]],
        decrypted_api_key: str,
        base_url: Optional[str] = None,
        scenario: str = "normal",
        **kwargs
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        統一串流調度
        """
        info = self.get_model_info(model_name)
        target_model = info["litellm_model"]

        # 檢查當前執行模式
        if settings.LLM_MODE == "mock":
            # 本機 Mock 模式：調度 FakeProvider
            async for chunk in self.fake_provider.acompletion(
                model=model_name,
                messages=messages,
                api_key=decrypted_api_key,
                stream=True,
                stream_options={"include_usage": True},
                scenario=scenario,
                **kwargs
            ):
                yield chunk
        else:
            # 正式 Live 模式 (僅限使用者在本機手動啟動，AI 不得主動呼叫)
            import litellm
            # 確保環境變數不殘留金鑰
            call_kwargs = {
                "model": target_model,
                "messages": messages,
                "api_key": decrypted_api_key,
                "stream": True,
                "stream_options": {"include_usage": True},
                "num_retries": 0,
                "max_tokens": info.get("max_output_tokens", 4096),
            }
            if base_url:
                call_kwargs["base_url"] = base_url

            response = await litellm.acompletion(**call_kwargs)
            async for chunk in response:
                yield chunk
