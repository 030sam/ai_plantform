"""
D-059：所有模型的「思考」開關——先判斷模型能不能思考，再依供應商送對的參數。

原則：不發任何聊天訊息去試（不花 Token），只讀「已經存在的能力資訊」。

雲端模型（沒有網址，或網址是 Google／Anthropic 官方網域）：
  1. config/model_registry.json 的 supports_thinking（選填，手動覆寫；目前沒有任何模型寫這欄）
  2. LiteLLM 內附模型資料（離線）的 supports_reasoning；同一筆資料的 thinking_always_on=true 表示無法關閉
  3. LiteLLM 的參數表：Gemini／Anthropic 對這個模型接受 reasoning_effort（例如 gemini-4-carbon、Claude 3.7 Sonnet
     在內附資料裡沒有 supports_reasoning，但 LiteLLM 依型號認得）。Gemini 只採用名稱明確是 gemini-3 以後的型號；
     OpenAI 相容端點對任何模型都接受，不能當證據。
  4. 都查不到 → 視為不支援（不顯示開關、不送參數）
  開啟時送 LiteLLM 的 reasoning_effort（設定 THINKING_REASONING_EFFORT，預設 medium），
  LiteLLM 依供應商轉成 Gemini thinkingConfig（含 includeThoughts）、Claude thinking、OpenAI reasoning_effort。
  例外：經 Gemini API 的雲端 Gemma 4 直接送 thinkingConfig.thinkingLevel（high＝開、minimal＝關，Google 文件）。

自架端點（其他網址：LM Studio、Ollama、llama.cpp…）：向伺服器讀「模型資訊」端點（不是聊天，不產生 Token）
  1. LM Studio  GET  {root}/api/v1/models     → capabilities.reasoning.allowed_options／default
  2. Ollama     POST {root}/api/show          → capabilities 含 "thinking"
  3. llama.cpp  GET  {root}/props             → chat_template 內有 enable_thinking（可開關）或 <think>（固定思考）
  4. 名稱規則：Gemma 4（D-052；PO 2026-12-05 實測 LM Studio 帶 chat_template_kwargs 會回思考）
  5. 都查不到 → 視為不支援
  三個端點同時查、各等 THINKING_PROBE_TIMEOUT_SECONDS 秒，結果快取 THINKING_PROBE_CACHE_SECONDS 秒。
  Mock 模式不連線（P1-32），只用名稱規則。

「關」的意思：不另外要求思考（跟加這個功能之前一樣）；只有伺服器明確說「預設會思考、而且可以關」時，
才主動送 enable_thinking=false。模型固定會思考（無法關閉）時一律送開啟參數，思考過程才會回傳顯示。

D-072 修正「關」沒有真的關（官方文件 platform.claude.com/docs/en/build-with-claude/thinking、
ai.google.dev/gemini-api/docs/thinking）：
  - Claude Opus 5、Sonnet 5、Haiku 5.5 不送參數時預設會思考（只是不顯示），關閉要送 thinking={"type": "disabled"}。
  - Claude Sonnet 5.5 不接受 disabled，最低是 thinking={"type": "between_tools"}（關掉回答前的思考）；
    LiteLLM 資料寫它固定思考，這裡改成可以關。
  - Gemini 2.5／3／4 除了 2.5 Flash-Lite 都預設會思考、大多不能完全關：關閉時送 reasoning_effort="none"，
    LiteLLM 轉成最低等級（thinkingLevel minimal／low 或 thinkingBudget 0）並且不回傳思考；
    Gemini 2.5 Pro 不能設 0，改送 thinkingBudget=128（最低值）。
  - 使用者在設定頁勾選「強制使用思考模式」（services/thinking_prefs.py）：雲端只限本來就會思考的模型，
    開關鎖定為開；自架模型查不到能力時也當作會思考（送 chat_template_kwargs.enable_thinking）。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import asdict, dataclass
from dataclasses import replace as dataclass_replace
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi.concurrency import run_in_threadpool

from app.core.config import settings
from app.services.reasoning import is_custom_endpoint, supports_gemma_thinking_toggle

logger = logging.getLogger("app.services.thinking_support")

# 送法
STYLE_EFFORT = "effort"  # 雲端：LiteLLM reasoning_effort
STYLE_TEMPLATE = "template"  # 自架：chat_template_kwargs.enable_thinking（LM Studio、llama.cpp、vLLM 等）
STYLE_OLLAMA = "ollama"  # 自架 Ollama：請求本文 reasoning_effort（Ollama OpenAI 相容文件列出的欄位）
# 經 Gemini API 的雲端 Gemma 4：Google 文件只支援 thinkingLevel high（開）／minimal（關），
# LiteLLM 的 reasoning_effort 會轉成 thinkingBudget（不適用），所以直接送 thinkingConfig
STYLE_GEMINI_LEVEL = "gemini_level"
STYLE_NONE = "none"

# D-072：「關」要送什麼
OFF_NONE = ""  # 不送（模型預設就不思考，或伺服器沒說）
OFF_ANTHROPIC_DISABLED = "anthropic_disabled"  # thinking={"type": "disabled"}
OFF_ANTHROPIC_BETWEEN_TOOLS = "anthropic_between_tools"  # thinking={"type": "between_tools"}（Sonnet 5.5）
OFF_GEMINI_NONE = "gemini_none"  # reasoning_effort="none" → 最低思考等級、不回傳思考
OFF_GEMINI_MIN_BUDGET = "gemini_min_budget"  # Gemini 2.5 Pro：thinkingBudget=128（不能設 0）

# Claude：不送 thinking 時預設就會思考、但可以關的模型（官方 thinking 文件的模型表）
_ANTHROPIC_OFF_MODES: Dict[str, str] = {
    "claude-opus-5": OFF_ANTHROPIC_DISABLED,
    "claude-sonnet-5": OFF_ANTHROPIC_DISABLED,
    "claude-haiku-5-5": OFF_ANTHROPIC_DISABLED,
    "claude-sonnet-5-5": OFF_ANTHROPIC_BETWEEN_TOOLS,
}

_VALID_EFFORTS = ("minimal", "low", "medium", "high")
_LMSTUDIO_EFFORTS = ("low", "medium", "high")


@dataclass(frozen=True)
class ThinkingSupport:
    supports_thinking: bool
    # False：模型固定會思考，開關鎖定為「開」
    can_disable: bool
    # registry | litellm | litellm_params | lmstudio | ollama | llamacpp | name_rule | unknown
    source: str
    custom_endpoint: bool
    style: str = STYLE_NONE
    # 伺服器說的預設（True＝不送參數也會思考）；None＝不知道
    default_on: Optional[bool] = None
    # LM Studio 回報可用的強度（例如 gpt-oss 的 low／medium／high）
    effort_options: Tuple[str, ...] = ()
    # D-072：「關」要送什麼（OFF_*）
    off_mode: str = OFF_NONE
    # D-072：使用者在設定頁勾選「強制使用思考模式」
    forced: bool = False

    def off_effect(self) -> str:
        """
        「關」實際的效果，給畫面說明用：
        off＝真的不思考；minimum＝降到最低思考量（Gemini）；default＝不另外要求（模型照自己的預設）；locked＝不能關。
        """
        if not self.supports_thinking:
            return "off"
        if not self.can_disable:
            return "locked"
        if self.off_mode in (OFF_ANTHROPIC_DISABLED, OFF_ANTHROPIC_BETWEEN_TOOLS):
            return "off"
        if self.off_mode in (OFF_GEMINI_NONE, OFF_GEMINI_MIN_BUDGET):
            return "minimum"
        if self.style == STYLE_GEMINI_LEVEL:
            return "minimum"
        if self.style == STYLE_TEMPLATE and self.default_on:
            return "off"
        if self.default_on:
            return "default"
        return "off"

    def public(self) -> Dict[str, Any]:
        """給前端的欄位（不含送法細節）。"""
        return {
            "supports_thinking": self.supports_thinking,
            "can_disable": self.can_disable,
            "source": self.source,
            "custom_endpoint": self.custom_endpoint,
            "forced": self.forced,
            "off_effect": self.off_effect(),
        }


def _unsupported(source: str, custom_endpoint: bool) -> ThinkingSupport:
    return ThinkingSupport(False, True, source, custom_endpoint, STYLE_NONE)


def configured_effort() -> str:
    value = str(getattr(settings, "THINKING_REASONING_EFFORT", "medium") or "").strip().lower()
    return value if value in _VALID_EFFORTS else "medium"


# ---------------------------------------------------------------------------
# 雲端：註冊表 → LiteLLM
# ---------------------------------------------------------------------------

_GEMINI_VERSION_RE = re.compile(r"^gemini-(\d+)(?:[.\-]|$)", re.IGNORECASE)


def _is_numbered_gemini_3_plus(bare_model: str) -> bool:
    m = _GEMINI_VERSION_RE.match((bare_model or "").strip())
    return bool(m) and int(m.group(1)) >= 3


def _is_cloud_gemma(provider: str, litellm_model: str) -> bool:
    bare = litellm_model.split("/", 1)[1] if "/" in litellm_model else litellm_model
    return provider == "gemini" and bare.lower().startswith("gemma-")


def _gemini_off_mode(bare_model: str) -> str:
    """
    D-072：Gemini 關閉時要送什麼（官方 thinking 文件：2.5 Flash-Lite 預設不思考，其他預設會思考）。
    只處理名稱明確是 gemini-2.5 以後的型號；其他（deep-research、robotics 等特殊模型）維持不送。
    """
    name = (bare_model or "").strip().lower()
    m = _GEMINI_VERSION_RE.match(name)
    if not m:
        return OFF_NONE
    major = int(m.group(1))
    if major < 2:
        return OFF_NONE
    if major == 2:
        if not name.startswith("gemini-2.5-"):
            return OFF_NONE
        if name.startswith("gemini-2.5-flash-lite"):
            return OFF_NONE  # 預設就不思考
        if name.startswith("gemini-2.5-pro"):
            return OFF_GEMINI_MIN_BUDGET  # 不能設 0
    return OFF_GEMINI_NONE


def _cloud_support_sync(model_name: str) -> ThinkingSupport:
    result = _cloud_support_base(model_name)
    if not result.supports_thinking:
        return result
    try:
        from app.services.llm import LLMService

        info = LLMService().get_model_info(model_name, base_url=None)
    except Exception:
        return result
    provider = str(info.get("provider") or "").lower()
    litellm_model = str(info.get("litellm_model") or "")
    bare = litellm_model.split("/", 1)[1] if "/" in litellm_model else litellm_model
    if _is_cloud_gemma(provider, litellm_model):
        # Google「Run Gemma with the Gemini API」：thinkingLevel high 開、minimal 關；不送參數時預設會思考（開發者論壇回報）
        return ThinkingSupport(True, True, result.source, False, STYLE_GEMINI_LEVEL, default_on=True)
    if result.style != STYLE_EFFORT:
        return result
    if provider == "anthropic":
        off_mode = _ANTHROPIC_OFF_MODES.get(bare.lower(), OFF_NONE)
        if off_mode:
            # 這幾個模型不送參數也會思考（只是不顯示），而且可以關；Sonnet 5.5 雖然 LiteLLM 寫固定思考，也能用 between_tools 關
            return dataclass_replace(result, can_disable=True, default_on=True, off_mode=off_mode)
        return result
    if provider == "gemini" and result.can_disable:
        off_mode = _gemini_off_mode(bare)
        if off_mode:
            return dataclass_replace(result, default_on=True, off_mode=off_mode)
    return result


def _is_thinking_always_on(litellm: Any, litellm_model: str) -> bool:
    """
    LiteLLM 內附資料的 thinking_always_on（例如 claude-sonnet-5-5）。用與 supports_reasoning 相同的查法
    （supports_factory），再直接查內附字典（含／不含供應商前綴）保險，任一個說是就算。
    """
    try:
        from litellm.utils import supports_factory

        if bool(supports_factory(model=litellm_model, custom_llm_provider=None, key="thinking_always_on")):
            return True
    except Exception:
        pass
    cost_map = getattr(litellm, "model_cost", None) or {}
    names = [litellm_model]
    if "/" in litellm_model:
        names.append(litellm_model.split("/", 1)[1])
    for name in names:
        entry = cost_map.get(name)
        if isinstance(entry, dict) and entry.get("thinking_always_on") is True:
            return True
    return False


def _cloud_support_base(model_name: str) -> ThinkingSupport:
    try:
        from app.services.model_registry import load_thinking_flags

        flags = load_thinking_flags()
        if model_name in flags:
            on = bool(flags[model_name])
            return ThinkingSupport(on, True, "registry", False, STYLE_EFFORT if on else STYLE_NONE)
    except Exception as exc:  # 註冊表壞掉時後端啟動就會失敗，這裡只保險
        logger.debug("讀取 supports_thinking 失敗：%s", type(exc).__name__)

    try:
        import litellm
        from app.services.llm import LLMService

        info = LLMService().get_model_info(model_name, base_url=None)
    except Exception:
        return _unsupported("unknown", False)
    litellm_model = str(info.get("litellm_model") or model_name)
    provider = str(info.get("provider") or "").lower()

    always_on = _is_thinking_always_on(litellm, litellm_model)
    try:
        model_info = litellm.get_model_info(model=litellm_model)
    except Exception:
        model_info = None

    try:
        if bool(litellm.supports_reasoning(model=litellm_model)):
            return ThinkingSupport(True, not always_on, "litellm", False, STYLE_EFFORT, default_on=True if always_on else None)
    except Exception:
        pass

    if provider in ("gemini", "anthropic") and "/" in litellm_model:
        bare = litellm_model.split("/", 1)[1]
        if provider == "gemini" and not _is_numbered_gemini_3_plus(bare):
            # LiteLLM 把「認不得版本的 Gemini 名稱」都當成 Gemini 3 以後（例如 antigravity），不能當證據；
            # 只接受名稱明確是 gemini-3 以後的型號
            return _unsupported("litellm" if model_info is not None else "unknown", False)
        try:
            params = litellm.get_supported_openai_params(model=bare, custom_llm_provider=provider) or []
        except Exception:
            params = []
        if "reasoning_effort" in params:
            return ThinkingSupport(True, not always_on, "litellm_params", False, STYLE_EFFORT)

    return _unsupported("litellm" if model_info is not None else "unknown", False)


# ---------------------------------------------------------------------------
# 自架：讀伺服器的模型資訊（解析函式不連線，方便測試）
# ---------------------------------------------------------------------------

def endpoint_root(base_url: str) -> str:
    """http://127.0.0.1:1234/v1 → http://127.0.0.1:1234（模型資訊端點都在根目錄）。"""
    url = (base_url or "").strip().rstrip("/")
    if url.lower().endswith("/v1"):
        url = url[:-3].rstrip("/")
    return url


def parse_lmstudio_models(payload: Any, model_name: str) -> Optional[ThinkingSupport]:
    """
    LM Studio /api/v1/models（官方文件 lmstudio.ai/docs/developer/rest/list）：
    capabilities.reasoning = {allowed_options: [off|on|low|medium|high], default}；沒有 reasoning 物件＝沒有思考設定。
    找到模型才回傳結果（支援或不支援）；找不到模型或格式不符回傳 None。
    """
    if not isinstance(payload, dict):
        return None
    models = payload.get("models")
    if not isinstance(models, list):
        return None
    target = (model_name or "").strip().lower()
    for m in models:
        if not isinstance(m, dict):
            continue
        ids = [str(m.get("key") or "")]
        for inst in m.get("loaded_instances") or []:
            if isinstance(inst, dict) and inst.get("id"):
                ids.append(str(inst["id"]))
        if target not in [i.lower() for i in ids if i]:
            continue
        caps = m.get("capabilities")
        reasoning = caps.get("reasoning") if isinstance(caps, dict) else None
        if not isinstance(reasoning, dict):
            return _unsupported("lmstudio", True)
        options = [str(o).lower() for o in (reasoning.get("allowed_options") or []) if isinstance(o, str)]
        default = str(reasoning.get("default") or "").lower()
        if not options and not default:
            return _unsupported("lmstudio", True)
        can_disable = "off" in options or not options
        default_on = None if not default else default != "off"
        efforts = tuple(o for o in options if o in _LMSTUDIO_EFFORTS)
        return ThinkingSupport(True, can_disable, "lmstudio", True, STYLE_TEMPLATE, default_on, efforts)
    return None


def parse_ollama_show(payload: Any) -> Optional[ThinkingSupport]:
    """Ollama /api/show（docs.ollama.com/capabilities/thinking）：capabilities 陣列含 "thinking" 表示會思考。"""
    if not isinstance(payload, dict):
        return None
    caps = payload.get("capabilities")
    if not isinstance(caps, list):
        return None
    if "thinking" in [str(c).lower() for c in caps]:
        return ThinkingSupport(True, True, "ollama", True, STYLE_OLLAMA)
    return _unsupported("ollama", True)


_TEMPLATE_TOGGLE_RE = re.compile(r"enable_thinking", re.IGNORECASE)
_TEMPLATE_THINK_TAG_RE = re.compile(r"<think>|<\|channel\|?>thought|<\|think\|>", re.IGNORECASE)


def parse_llamacpp_props(payload: Any) -> Optional[ThinkingSupport]:
    """llama.cpp /props：看載入模型的 chat_template 有沒有思考開關（enable_thinking）或思考標籤。"""
    if not isinstance(payload, dict):
        return None
    template = payload.get("chat_template")
    if not isinstance(template, str) or not template.strip():
        return None
    if _TEMPLATE_TOGGLE_RE.search(template):
        return ThinkingSupport(True, True, "llamacpp", True, STYLE_TEMPLATE)
    if _TEMPLATE_THINK_TAG_RE.search(template):
        return ThinkingSupport(True, False, "llamacpp", True, STYLE_TEMPLATE, default_on=True)
    return _unsupported("llamacpp", True)


_probe_cache: Dict[Tuple[str, str, bool], Tuple[float, Optional[ThinkingSupport]]] = {}


def clear_probe_cache() -> None:
    _probe_cache.clear()


def _make_probe_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=float(settings.THINKING_PROBE_TIMEOUT_SECONDS))


async def _probe_self_hosted(root: str, model_name: str, api_key: Optional[str]) -> Optional[ThinkingSupport]:
    """
    同時查三種伺服器的模型資訊端點，依 LM Studio → Ollama → llama.cpp 的順序採用第一個有答案的。
    Mock 模式不連線（P1-32）。任何錯誤都當作「查不到」，不影響聊天。
    """
    if settings.LLM_MODE == "mock" or not root:
        return None
    headers: Dict[str, str] = {}
    if api_key and api_key != "local-no-key":
        headers["Authorization"] = f"Bearer {api_key}"

    async def get_json(client: httpx.AsyncClient, method: str, url: str, body: Optional[dict] = None) -> Any:
        try:
            if method == "POST":
                resp = await client.post(url, headers=headers, json=body)
            else:
                resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return None
            return resp.json()
        except Exception:
            return None

    async with _make_probe_client() as client:
        lm, ol, lc = await asyncio.gather(
            get_json(client, "GET", f"{root}/api/v1/models"),
            get_json(client, "POST", f"{root}/api/show", {"model": model_name}),
            get_json(client, "GET", f"{root}/props"),
        )
    for result in (parse_lmstudio_models(lm, model_name), parse_ollama_show(ol), parse_llamacpp_props(lc)):
        if result is not None:
            return result
    return None


async def _cached_probe(root: str, model_name: str, api_key: Optional[str]) -> Optional[ThinkingSupport]:
    key = (root, model_name, bool(api_key and api_key != "local-no-key"))
    now = time.monotonic()
    hit = _probe_cache.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]
    result = await _probe_self_hosted(root, model_name, api_key)
    ttl = max(0, int(settings.THINKING_PROBE_CACHE_SECONDS))
    if ttl:
        _probe_cache[key] = (now + ttl, result)
    return result


async def resolve_thinking_support(
    model_name: str,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> ThinkingSupport:
    """
    判斷這個模型能不能思考（不發聊天訊息）。base_url 是已依金鑰規則決定好的實際網址。
    D-072：再套用使用者的「強制使用思考模式」設定。
    """
    detected = await _detect_thinking_support(model_name, base_url, api_key)
    model = (model_name or "").strip()
    if not model:
        return detected
    try:
        from app.services.thinking_prefs import is_thinking_forced

        forced = await is_thinking_forced(model, detected.custom_endpoint)
    except Exception as exc:  # 設定檔讀不到就當作沒勾，不影響聊天
        logger.debug("讀取強制思考設定失敗：%s", type(exc).__name__)
        forced = False
    return apply_forced(detected, forced)


def apply_forced(support: ThinkingSupport, forced: bool) -> ThinkingSupport:
    """
    D-072：套用「強制使用思考模式」。
    - 本來就會思考：開關鎖定為開（每次都送開啟參數）。
    - 自架模型查不到思考能力：當作會思考，送 chat_template_kwargs.enable_thinking=true。
    - 雲端模型不會思考：不理會（送思考參數會直接錯誤；設定頁也不讓勾）。
    """
    if not forced:
        return support
    if support.supports_thinking:
        return dataclass_replace(support, can_disable=False, forced=True)
    if support.custom_endpoint:
        return ThinkingSupport(True, False, "user", True, STYLE_TEMPLATE, forced=True)
    return support


async def _detect_thinking_support(
    model_name: str,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
) -> ThinkingSupport:
    model = (model_name or "").strip()
    if not model:
        return _unsupported("unknown", is_custom_endpoint(base_url))
    if not is_custom_endpoint(base_url):
        return await run_in_threadpool(_cloud_support_sync, model)

    probed = await _cached_probe(endpoint_root(base_url or ""), model, api_key)
    if probed is not None and probed.supports_thinking:
        return probed
    if supports_gemma_thinking_toggle(model, base_url):
        # D-052：伺服器沒說（或舊版 LM Studio），但 Gemma 4 已由 PO 實測可用
        return ThinkingSupport(True, True, "name_rule", True, STYLE_TEMPLATE)
    if probed is not None:
        return probed
    return _unsupported("unknown", True)


# ---------------------------------------------------------------------------
# 依能力組出要給 LLMService.stream_chat 的參數
# ---------------------------------------------------------------------------

def thinking_request_kwargs(support: ThinkingSupport, thinking_on: bool) -> Dict[str, Any]:
    """
    回傳要額外傳給 stream_chat 的參數（reasoning_effort 或 extra_body），不支援思考時回傳 {}。
    want＝使用者開了思考，或模型固定會思考（無法關閉時仍要送，思考過程才會回傳）。
    """
    if not support.supports_thinking:
        return {}
    want = bool(thinking_on) or not support.can_disable
    effort = configured_effort()

    if not want:
        # D-072：「關」要真的關（或降到最低）
        if support.off_mode == OFF_ANTHROPIC_DISABLED:
            return {"thinking": {"type": "disabled"}}
        if support.off_mode == OFF_ANTHROPIC_BETWEEN_TOOLS:
            return {"thinking": {"type": "between_tools"}}
        if support.off_mode == OFF_GEMINI_NONE:
            return {"reasoning_effort": "none"}
        if support.off_mode == OFF_GEMINI_MIN_BUDGET:
            return {"thinking_config": {"thinkingBudget": 128, "includeThoughts": False}}

    if support.style == STYLE_EFFORT:
        return {"reasoning_effort": effort} if want else {}

    if support.style == STYLE_GEMINI_LEVEL:
        if want:
            return {"thinking_config": {"thinkingLevel": "high", "includeThoughts": True}}
        return {"thinking_config": {"thinkingLevel": "minimal", "includeThoughts": False}}

    if support.style == STYLE_OLLAMA:
        return {"extra_body": {"reasoning_effort": effort}} if want else {}

    if support.style == STYLE_TEMPLATE:
        if want:
            body: Dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": True}}
            if support.effort_options:
                # LM Studio 回報可選強度（gpt-oss 類）：送設定的強度，不在清單內就用清單中間那個
                opts = list(support.effort_options)
                body["reasoning_effort"] = effort if effort in opts else opts[len(opts) // 2]
            return {"extra_body": body}
        if support.can_disable and support.default_on:
            # 伺服器說預設會思考、而且可以關：明確關掉（例如 Qwen3）
            return {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
        return {}

    return {}


def support_as_dict(support: ThinkingSupport) -> Dict[str, Any]:
    """除錯／測試用：完整欄位。"""
    data = asdict(support)
    data["effort_options"] = list(support.effort_options)
    return data


__all__: List[str] = [
    "ThinkingSupport",
    "STYLE_EFFORT",
    "STYLE_TEMPLATE",
    "STYLE_OLLAMA",
    "STYLE_GEMINI_LEVEL",
    "STYLE_NONE",
    "OFF_NONE",
    "OFF_ANTHROPIC_DISABLED",
    "OFF_ANTHROPIC_BETWEEN_TOOLS",
    "OFF_GEMINI_NONE",
    "OFF_GEMINI_MIN_BUDGET",
    "apply_forced",
    "clear_probe_cache",
    "configured_effort",
    "endpoint_root",
    "parse_lmstudio_models",
    "parse_ollama_show",
    "parse_llamacpp_props",
    "resolve_thinking_support",
    "thinking_request_kwargs",
    "support_as_dict",
]
