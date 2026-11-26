import os
from typing import AsyncGenerator, Dict, Any, List, Optional

# 依 expected-issues.md E1：停用遠端 GitHub 價格表，使用本機備援，避免連線逾時或阻塞
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from app.core.config import settings
from app.services.fake_provider import FakeProvider

# 模型註冊表 (依 D-002 與 expected-issues.md E1：不依賴 LiteLLM 內建表)
# 依官方發布時間由新到舊排序
MODEL_REGISTRY: Dict[str, Dict[str, Any]] = {
    # === Google Gemini 4 系列 (最新) ===
    "gemini-4-hydrogen": {
        "litellm_model": "gemini/gemini-4-hydrogen",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-4-argon": {
        "litellm_model": "gemini/gemini-4-argon",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-4-carbon": {
        "litellm_model": "gemini/gemini-4-carbon",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-4-neon": {
        "litellm_model": "gemini/gemini-4-neon",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemma-4-31b": {
        "litellm_model": "gemini/gemma-4-31b",
        "provider": "gemini",
        "context_window": 131072,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemma-4-26b": {
        "litellm_model": "gemini/gemma-4-26b",
        "provider": "gemini",
        "context_window": 131072,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 3.8 系列 ===
    "gemini-3.8-flash": {
        "litellm_model": "gemini/gemini-3.8-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 3.6 系列 ===
    "gemini-3.6-flash": {
        "litellm_model": "gemini/gemini-3.6-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 3.5 系列 ===
    "gemini-3.5-flash-lite": {
        "litellm_model": "gemini/gemini-3.5-flash-lite",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 3.1 系列 ===
    "gemini-3.1-flash-lite": {
        "litellm_model": "gemini/gemini-3.1-flash-lite",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-3.1-pro": {
        "litellm_model": "gemini/gemini-3.1-pro",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 3 系列 ===
    "gemini-3-flash": {
        "litellm_model": "gemini/gemini-3-flash",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 2.5 系列 ===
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
    "gemini-2.5-flash-lite": {
        "litellm_model": "gemini/gemini-2.5-flash-lite",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    # === Google Gemini 2.0 系列 ===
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
    # === Google Gemini 1.5 系列 ===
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
    # === 特化與 Agent 系列 ===
    "antigravity": {
        "litellm_model": "gemini/antigravity",
        "provider": "gemini",
        "context_window": 1048576,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "deep-research-pro-preview": {
        "litellm_model": "gemini/deep-research-pro-preview",
        "provider": "gemini",
        "context_window": 2097152,
        "max_output_tokens": 8192,
        "default_thinking": None,
    },
    "gemini-decision-1": {
        "litellm_model": "gemini/gemini-decision-1",
        "provider": "gemini",
        "context_window": 131072,
        "max_output_tokens": 4096,
        "default_thinking": None,
    },
    "gemini-robotics-er-2-preview": {
        "litellm_model": "gemini/gemini-robotics-er-2-preview",
        "provider": "gemini",
        "context_window": 262144,
        "max_output_tokens": 4096,
        "default_thinking": None,
    },
    # === Anthropic Claude 系列 (由新到舊) ===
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


def _count_cjk_aware_text_tokens(text: str) -> int:
    """
    針對無分詞器可用時的退回估算：區分 CJK／全形字元（約 1.5 token/字）與 ASCII（約 4 字元/token），
    避免中文字串因純字數除以 4 而被嚴重低估。
    """
    if not text:
        return 0
    cjk_chars = 0
    other_chars = 0
    for ch in text:
        code = ord(ch)
        if (
            0x2E80 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF
            or 0xFE30 <= code <= 0xFE4F
            or 0xFF00 <= code <= 0xFFEF
            or 0xAC00 <= code <= 0xD7AF
        ):
            cjk_chars += 1
        else:
            other_chars += 1
    est = ((cjk_chars * 3 + 1) // 2) + ((other_chars + 3) // 4)
    return max(est, 1)


def _extract_message_text(msg: Dict[str, Any]) -> str:
    content = msg.get("content", "")
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content) if content is not None else ""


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

    def get_model_info(self, model_name: str, base_url: Optional[str] = None) -> Dict[str, Any]:
        # 若指定自架/自訂 API 位置（非 Google / Anthropic 官方網域），優先視為自架 OpenAI 相容端點
        clean_base_url = (base_url or "").strip()
        is_custom_endpoint = bool(
            clean_base_url
            and "generativelanguage.googleapis.com" not in clean_base_url.lower()
            and "api.anthropic.com" not in clean_base_url.lower()
        )
        known_litellm_prefixes = {
            "openai", "ollama", "ollama_chat", "anthropic", "gemini",
            "vertex_ai", "vllm", "huggingface", "azure", "litellm_proxy",
            "deepseek", "groq", "mistral", "cohere", "bedrock",
        }

        if is_custom_endpoint:
            if "/" in model_name:
                first_seg = model_name.split("/", 1)[0].lower()
                if first_seg in known_litellm_prefixes:
                    return {
                        "litellm_model": model_name,
                        "provider": first_seg,
                        "context_window": 131072,
                        "max_output_tokens": 8192,
                    }
            # 含組織前綴的模型名 (如 LM Studio 的 google/gemma-4-e2b、meta-llama/...) 或無前綴模型名
            # 統一補上 openai/ 讓 LiteLLM 以 OpenAI 相容協議呼叫 base_url
            return {
                "litellm_model": f"openai/{model_name}",
                "provider": "openai",
                "context_window": 131072,
                "max_output_tokens": 8192,
            }

        if model_name in MODEL_REGISTRY:
            return MODEL_REGISTRY[model_name]

        # 智慧推斷供應商與前綴
        lower_name = model_name.lower()
        if "gemini" in lower_name or "gemma" in lower_name or model_name in ("antigravity", "deep-research-pro-preview", "computer-use-preview"):
            return {
                "litellm_model": f"gemini/{model_name}" if not model_name.startswith("gemini/") else model_name,
                "provider": "gemini",
                "context_window": 1048576,
                "max_output_tokens": 8192,
            }
        elif "claude" in lower_name:
            return {
                "litellm_model": f"anthropic/{model_name}" if not model_name.startswith("anthropic/") else model_name,
                "provider": "anthropic",
                "context_window": 200000,
                "max_output_tokens": 8192,
            }

        # 已帶有明確 LiteLLM 供應商前綴 (例如 ollama/llama3、openai/qwen2.5、vllm/...)
        if "/" in model_name:
            prefix = model_name.split("/", 1)[0].lower()
            if prefix in known_litellm_prefixes:
                return {
                    "litellm_model": model_name,
                    "provider": prefix,
                    "context_window": 131072,
                    "max_output_tokens": 8192,
                }

        # 通用 fallback
        return {
            "litellm_model": model_name,
            "provider": "unknown",
            "context_window": 8000,
            "max_output_tokens": 4096,
        }

    def estimate_tokens(
        self,
        model_name: str,
        messages: List[Dict[str, Any]],
        base_url: Optional[str] = None,
    ) -> int:
        """預估對話訊息清單的 Token 數（優先使用 litellm.token_counter；僅於異常時退回 CJK 感知估算）。"""
        if not messages:
            return 0
        # 注意：LITELLM_LOCAL_MODEL_COST_MAP="True" 僅停用遠端價格表抓檔，不應跳過本機離線 token_counter。
        target_model = self.get_model_info(model_name, base_url=base_url)["litellm_model"]
        try:
            import litellm
            count = int(litellm.token_counter(model=target_model, messages=messages))
            if count > 0:
                return count
        except Exception:
            pass

        total = 0
        for msg in messages:
            txt = _extract_message_text(msg)
            if txt:
                total += _count_cjk_aware_text_tokens(txt) + 4
        return max(total, 1)

    def estimate_text_tokens(
        self,
        model_name: str,
        text: str,
        base_url: Optional[str] = None,
    ) -> int:
        """預估純文字字串的 Token 數（空白字串回傳 0）。"""
        if not text:
            return 0
        target_model = self.get_model_info(model_name, base_url=base_url)["litellm_model"]
        try:
            import litellm
            count = int(litellm.token_counter(model=target_model, text=text))
            if count > 0:
                return count
        except Exception:
            pass
        return _count_cjk_aware_text_tokens(text)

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
        info = self.get_model_info(model_name, base_url=base_url)
        target_model = info["litellm_model"]

        # 雙重防禦：確保傳入 litellm 的 model 一定包含供應商前綴 (避免拋出 LLM Provider NOT provided)
        if "/" not in target_model:
            lower_target = target_model.lower()
            if any(k in lower_target for k in ["gemini", "gemma", "antigravity", "banana", "robotics", "deep-research", "decision"]):
                target_model = f"gemini/{target_model}"
            elif "claude" in lower_target:
                target_model = f"anthropic/{target_model}"
            elif base_url:
                target_model = f"openai/{target_model}"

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
            from app.services.llm_patches import apply_gemini_stream_chunk_patch
            apply_gemini_stream_chunk_patch()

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
