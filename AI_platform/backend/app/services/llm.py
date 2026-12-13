import logging
import os
from typing import AsyncGenerator, Dict, Any, List, Optional

# 依 expected-issues.md E1：停用遠端 GitHub 價格表，使用本機備援，避免連線逾時或阻塞
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
# D-034：LiteLLM 1.109.3 的離線模式。LiteLLM 自行抓取的價格表、檢查與 tokenizer 一律改用套件內附版本或略過，
# 不會連外更新（實際的模型 API 呼叫不受影響）。必須在第一次 import litellm 之前設定。
# 只有在啟動前於系統環境變數明確設為 false 才會關閉（不建議）。
os.environ.setdefault("LITELLM_OFFLINE_MODE", "true")


_litellm_version_cache: dict = {}


def _installed_litellm_version():
    """
    查詢已安裝的 litellm 版本並快取（只查一次）。
    importlib.metadata 每次呼叫都會掃描 site-packages 的套件資訊；/api/health 會被頻繁呼叫，
    且在 PDF 解析執行緒佔用 GIL 時，這段同步檔案掃描會被放大成明顯延遲（T-P2-12 曾因此超過 250ms）。
    """
    if "v" not in _litellm_version_cache:
        try:
            from importlib.metadata import version as _pkg_version

            _litellm_version_cache["v"] = _pkg_version("litellm")
        except Exception:
            _litellm_version_cache["v"] = None
    return _litellm_version_cache["v"]


def litellm_offline_status() -> dict:
    """回傳 LiteLLM 離線狀態，供 /api/health 與介面提示使用（D-034）。"""
    offline = os.environ.get("LITELLM_OFFLINE_MODE", "").strip().lower() == "true"
    local_cost_map = os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP", "").strip().lower() == "true"
    version = _installed_litellm_version()
    return {
        "offline_mode": offline,
        "local_cost_map": local_cost_map,
        "litellm_version": version,
        "message": (
            "離線模式：不連外更新價格表，使用 LiteLLM 內附資料"
            if (offline or local_cost_map)
            else "LiteLLM 可能連外更新價格表"
        ),
    }

from app.core.config import settings
from app.services.fake_provider import FakeProvider


_token_counter_warned = False


def warn_token_counter_failure(exc: BaseException) -> None:
    """litellm.token_counter 失敗而改用 CJK 估算時記錄一次警告（D-032：避免估算靜默偏低）。"""
    global _token_counter_warned
    if _token_counter_warned:
        return
    _token_counter_warned = True
    import logging

    logging.getLogger("app.services.llm").warning(
        "litellm.token_counter 失敗，改用 CJK 啟發式估算（數值可能偏低）：%s: %s",
        type(exc).__name__,
        str(exc)[:300],
    )

# 模型註冊表（P-13，2026-11-29）：改由 AI_platform/config/model_registry.json 載入，新增模型只需改設定檔。
# 依 expected-issues.md E1：本表優先；表中查無的模型才讀 LiteLLM 內建資料（見 _litellm_model_limits）。
# 檔案缺失或格式錯誤會在匯入時拋出 ModelRegistryError，讓後端啟動即失敗並顯示原因。
from app.services.model_registry import load_model_registry

MODEL_REGISTRY: Dict[str, Dict[str, Any]] = load_model_registry()

# 自架端點查不到上限時的滑動視窗大小（維持原值）。自架端點的輸出上限交給伺服器自己決定，不送 max_tokens。
SELF_HOSTED_CONTEXT_WINDOW = 131072
# Anthropic API 必須帶 max_tokens（expected-issues.md E6）；註冊表與 LiteLLM 都查不到時才用這個保守值。
ANTHROPIC_FALLBACK_MAX_TOKENS = 8192


def _litellm_model_limits(litellm_model: str) -> Dict[str, int]:
    """
    從 LiteLLM 內附資料（離線，只讀記憶體字典）查詢模型的輸入／輸出上限，供註冊表查無的模型使用（P-13）。
    回傳可能含 "context_window"、"max_output_tokens"；查不到或資料不合理時回傳空 dict。
    LiteLLM 部分資料有誤植（D-034：輸出上限寫成與輸入相同），因此輸出上限 >= 輸入上限時不採用輸出值。
    """
    try:
        import litellm

        cost_map = getattr(litellm, "model_cost", None) or {}
    except Exception:
        return {}
    names = [litellm_model]
    if "/" in litellm_model:
        names.append(litellm_model.split("/", 1)[1])
    for name in names:
        entry = cost_map.get(name)
        if not isinstance(entry, dict):
            continue
        result: Dict[str, int] = {}
        max_in = entry.get("max_input_tokens")
        max_out = entry.get("max_output_tokens")
        if isinstance(max_in, int) and not isinstance(max_in, bool) and max_in > 0:
            result["context_window"] = max_in
        if isinstance(max_out, int) and not isinstance(max_out, bool) and max_out > 0:
            if "context_window" not in result or max_out < result["context_window"]:
                result["max_output_tokens"] = max_out
        if result:
            return result
    return {}


def _with_litellm_limits(info: Dict[str, Any]) -> Dict[str, Any]:
    """以 LiteLLM 內附上限覆蓋推測預設值；LiteLLM 查不到時維持原推測值。"""
    limits = _litellm_model_limits(info["litellm_model"])
    if limits:
        info = {**info, **limits}
    return info


def build_live_call_kwargs(
    info: Dict[str, Any],
    target_model: str,
    messages: List[Dict[str, Any]],
    decrypted_api_key: str,
    base_url: Optional[str] = None,
    extra_body: Optional[Dict[str, Any]] = None,
    reasoning_effort: Optional[str] = None,
    thinking_config: Optional[Dict[str, Any]] = None,
    thinking: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    組出 Live 模式呼叫 litellm.acompletion 的參數（P-13 抽出，方便在 Mock 測試中直接驗證，不需切到 live）。
    - 有 max_output_tokens 才送 max_tokens。
    - 自架端點（max_output_tokens 為 None）不送 max_tokens，由伺服器依模型自行決定，避免回答被截斷。
    - Anthropic 一定要帶 max_tokens，查不到時用 ANTHROPIC_FALLBACK_MAX_TOKENS。
    """
    call_kwargs: Dict[str, Any] = {
        "model": target_model,
        "messages": messages,
        "api_key": decrypted_api_key,
        "stream": True,
        "stream_options": {"include_usage": True},
        "num_retries": 0,
    }
    max_tokens = info.get("max_output_tokens")
    if max_tokens is None and (
        info.get("provider") == "anthropic" or target_model.lower().startswith("anthropic/")
    ):
        max_tokens = ANTHROPIC_FALLBACK_MAX_TOKENS
    if max_tokens is not None:
        call_kwargs["max_tokens"] = int(max_tokens)
    if base_url:
        call_kwargs["base_url"] = base_url
    if extra_body:
        # D-052：例如 Gemma 4 思考 {"chat_template_kwargs": {"enable_thinking": True}}，原樣放進請求本文
        call_kwargs["extra_body"] = extra_body
    if reasoning_effort:
        # D-059：雲端模型思考，LiteLLM 會轉成 Gemini thinkingConfig／Claude thinking／OpenAI reasoning_effort
        call_kwargs["reasoning_effort"] = reasoning_effort
    if thinking_config:
        # D-059：經 Gemini API 的雲端 Gemma 4 用 thinkingLevel（LiteLLM 會原樣放進 generationConfig.thinkingConfig）
        call_kwargs["thinkingConfig"] = thinking_config
    if thinking:
        # D-072：Claude 關閉思考（{"type": "disabled"} 或 Sonnet 5.5 的 {"type": "between_tools"}），LiteLLM 原樣送出
        call_kwargs["thinking"] = thinking
    return call_kwargs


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
                        "context_window": SELF_HOSTED_CONTEXT_WINDOW,
                        # P-13：自架端點不送 max_tokens（Anthropic 例外，見 build_live_call_kwargs）
                        "max_output_tokens": None,
                    }
            # 含組織前綴的模型名 (如 LM Studio 的 google/gemma-4-e2b、meta-llama/...) 或無前綴模型名
            # 統一補上 openai/ 讓 LiteLLM 以 OpenAI 相容協議呼叫 base_url
            return {
                "litellm_model": f"openai/{model_name}",
                "provider": "openai",
                "context_window": SELF_HOSTED_CONTEXT_WINDOW,
                # P-13：原本固定 8192，LM Studio 等自架模型（特別是會先思考的模型）回答會被截斷；改由伺服器決定
                "max_output_tokens": None,
            }

        if model_name in MODEL_REGISTRY:
            return dict(MODEL_REGISTRY[model_name])

        # 以下為註冊表查無的模型：先依名稱推測供應商與預設上限，再以 LiteLLM 內附資料覆蓋（E1）

        # 智慧推斷供應商與前綴
        lower_name = model_name.lower()
        if "gemini" in lower_name or "gemma" in lower_name or model_name in ("antigravity", "deep-research-pro-preview", "computer-use-preview"):
            return _with_litellm_limits({
                "litellm_model": f"gemini/{model_name}" if not model_name.startswith("gemini/") else model_name,
                "provider": "gemini",
                "context_window": 1048576,
                "max_output_tokens": 8192,
            })
        elif "claude" in lower_name:
            return _with_litellm_limits({
                "litellm_model": f"anthropic/{model_name}" if not model_name.startswith("anthropic/") else model_name,
                "provider": "anthropic",
                "context_window": 200000,
                "max_output_tokens": 8192,
            })

        # 已帶有明確 LiteLLM 供應商前綴 (例如 ollama/llama3、openai/qwen2.5、vllm/...)
        if "/" in model_name:
            prefix = model_name.split("/", 1)[0].lower()
            if prefix in known_litellm_prefixes:
                return _with_litellm_limits({
                    "litellm_model": model_name,
                    "provider": prefix,
                    "context_window": 131072,
                    "max_output_tokens": 8192,
                })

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
        except Exception as exc:
            warn_token_counter_failure(exc)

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
        except Exception as exc:
            warn_token_counter_failure(exc)
        return _count_cjk_aware_text_tokens(text)

    async def stream_chat(
        self,
        model_name: str,
        messages: List[Dict[str, Any]],
        decrypted_api_key: str,
        base_url: Optional[str] = None,
        scenario: str = "normal",
        extra_body: Optional[Dict[str, Any]] = None,
        reasoning_effort: Optional[str] = None,
        thinking_config: Optional[Dict[str, Any]] = None,
        thinking: Optional[Dict[str, Any]] = None,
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

            # 確保環境變數不殘留金鑰（api_key 只以參數傳入）
            call_kwargs = build_live_call_kwargs(
                info,
                target_model,
                messages,
                decrypted_api_key,
                base_url=base_url,
                extra_body=extra_body,
                reasoning_effort=reasoning_effort,
                thinking_config=thinking_config,
                thinking=thinking,
            )

            response = await litellm.acompletion(**call_kwargs)
            try:
                async for chunk in response:
                    yield chunk
            finally:
                # D-055（掃描 M1）：停止生成或提早結束時明確關閉上游連線，
                # 讓 LM Studio 等自架伺服器知道可以停止產生（不然會在背景繼續算到結束）
                closer = getattr(response, "aclose", None)
                if callable(closer):
                    try:
                        await closer()
                    except Exception as close_err:
                        logging.getLogger("app.services.llm").debug("關閉上游串流失敗：%s", close_err)

    async def generate_image(
        self,
        model_name: str,
        prompt: str,
        size: str,
        decrypted_api_key: str,
        base_url: str,
        scenario: str = "normal",
    ) -> bytes:
        """
        D-049（模組 E）：向自架 OpenAI 相容生圖伺服器要一張圖，回傳圖片位元組。
        Mock 模式走 FakeProvider（不連外，#14）；Live 模式以 httpx 直連，金鑰只以參數傳入（#1）、不重試（#16）。
        """
        if settings.LLM_MODE == "mock":
            return await self.fake_provider.generate_image(
                model=model_name, prompt=prompt, size=size, api_key=decrypted_api_key, scenario=scenario
            )
        from app.services.image_generation import request_openai_compatible_image

        return await request_openai_compatible_image(
            base_url=base_url,
            model=model_name,
            prompt=prompt,
            size=size,
            api_key=decrypted_api_key,
            timeout_seconds=float(settings.IMAGE_GEN_TIMEOUT_SECONDS),
        )
