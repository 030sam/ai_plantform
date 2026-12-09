"""
D-052：模型思考過程（reasoning）的開啟與拆分。

1. 開啟（只對自架端點的 Gemma 4）：請求多帶 `chat_template_kwargs: {"enable_thinking": true}`，
   由伺服器的 chat template 自己放入 `<|think|>`（Google 官方文件 ai.google.dev/gemma/docs/capabilities/thinking）。
   PO 2026-12-05 對 LM Studio 實測：這樣會回 `reasoning_content`，`content` 是乾淨的答案。
   不改訊息內容、不寫進資料庫（#12）。雲端模型（Gemini、Claude）不帶。
2. 拆分：上游回傳思考內容有兩種方式
   - 獨立欄位：`delta.reasoning_content`（LM Studio 設定 Reasoning Parsing 後、DeepSeek 等；LiteLLM 會把 `delta.reasoning`
     也轉成 `reasoning_content`），直接當思考內容。
   - 夾在正文裡的標籤：`<think>…</think>`，或 Gemma 4 原生的 `<|channel>thought…<channel|>`（LM Studio 沒設定拆分時）。
     由 `ReasoningTagSplitter` 邊串流邊拆，標籤被切在兩個 chunk 之間也能正確處理。
   思考內容不送回模型（Google 建議多輪對話要移除上一輪的思考），只存在回答的 `metadata.reasoning`，供畫面點開查看。
3. D-059：開關擴大到所有模型。「能不能思考、要送什麼參數」改由 services/thinking_support.py 判斷，
   這裡的 Gemma 4 名稱規則只當自架端點查不到能力資訊時的備援。
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# Gemma 4 的思考開關 token（放在 system 開頭；目前改用 chat_template_kwargs，見上方說明 1）
GEMMA_THINK_TOKEN = "<|think|>"

# 自架端點上被視為 Gemma 4 的模型名稱（例：google/gemma-4-e2b、gemma-4-E2B-it-GGUF、gemma4:e2b）
_GEMMA4_NAME_RE = re.compile(r"gemma[-_ .:]?4(?![0-9])", re.IGNORECASE)

# 思考內容存檔上限（字元）；超過時保留開頭並標示已截斷
REASONING_STORE_MAX_CHARS = 20000

# 正文裡可能出現的思考標籤（開始, 結束）
_TAG_PAIRS: Tuple[Tuple[str, str], ...] = (
    ("<think>", "</think>"),
    ("<|channel>thought", "<channel|>"),
)


def is_custom_endpoint(base_url: Optional[str]) -> bool:
    """與 LLMService.get_model_info 相同的判斷：有網址且不是 Google／Anthropic 官方網域。"""
    url = (base_url or "").strip().lower()
    return bool(url and "generativelanguage.googleapis.com" not in url and "api.anthropic.com" not in url)


def supports_gemma_thinking_toggle(model_name: str, base_url: Optional[str]) -> bool:
    """這個模型能不能用「思考」開關（自架端點上的 Gemma 4）。"""
    return is_custom_endpoint(base_url) and bool(_GEMMA4_NAME_RE.search(model_name or ""))


def thinking_extra_body() -> Dict[str, Any]:
    """開啟 Gemma 4 思考時，要額外放進請求本文的欄位（經 LiteLLM 的 extra_body 送出）。"""
    return {"chat_template_kwargs": {"enable_thinking": True}}


def apply_thinking_token(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    （目前未使用：保留給不支援 chat_template_kwargs 的伺服器）
    回傳新的訊息清單：第一則 system 開頭加上 `<|think|>`；沒有 system 時在最前面新增一則。
    不修改傳入的清單（資料庫與用量估算用的是原本那份）。
    """
    result = [dict(m) for m in messages]
    if result and result[0].get("role") == "system":
        content = result[0].get("content")
        if isinstance(content, str):
            if not content.startswith(GEMMA_THINK_TOKEN):
                result[0]["content"] = f"{GEMMA_THINK_TOKEN}{content}"
            return result
        if isinstance(content, list):
            result[0]["content"] = [{"type": "text", "text": GEMMA_THINK_TOKEN}, *content]
            return result
    return [{"role": "system", "content": GEMMA_THINK_TOKEN}, *result]


class ReasoningTagSplitter:
    """
    把正文串流裡的思考標籤拆出來。feed() 回傳 (思考文字, 正文文字)；結束時呼叫 flush()。
    - 只處理「回答開頭」的思考區塊：正文已經開始輸出後再出現的標籤，照原樣當正文（避免誤判程式碼範例裡的 <think>）。
    - 標籤可能被切成兩半，所以結尾若像標籤的開頭，先保留到下一個 chunk 再判斷。
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._in_think = False
        self._end_tag = ""
        self._content_started = False
        self._strip_leading = False  # 剛進入思考區：開頭換行不算
        self._had_think = False  # 出現過思考區：正文開頭的空白不算
        self.ended_in_think = False  # D-055：flush 時思考標籤還沒結束（模型沒寫結束標籤）

    @staticmethod
    def _partial_suffix_len(text: str, tags: List[str]) -> int:
        """text 結尾與任一標籤開頭相同的最長長度（要先保留、等下一個 chunk）。"""
        best = 0
        for tag in tags:
            for n in range(min(len(tag) - 1, len(text)), 0, -1):
                if text.endswith(tag[:n]):
                    best = max(best, n)
                    break
        return best

    def feed(self, text: str) -> Tuple[str, str]:
        if not text:
            return "", ""
        self._buffer += text
        reasoning_out: List[str] = []
        content_out: List[str] = []

        while self._buffer:
            if self._in_think:
                if self._strip_leading:
                    self._buffer = self._buffer.lstrip("\r\n")
                    if not self._buffer:
                        break
                    self._strip_leading = False
                idx = self._buffer.find(self._end_tag)
                if idx >= 0:
                    reasoning_out.append(self._buffer[:idx])
                    self._buffer = self._buffer[idx + len(self._end_tag):]
                    self._in_think = False
                    self._had_think = True
                    continue
                keep = self._partial_suffix_len(self._buffer, [self._end_tag])
                reasoning_out.append(self._buffer[: len(self._buffer) - keep])
                self._buffer = self._buffer[len(self._buffer) - keep:]
                break

            if self._content_started:
                content_out.append(self._buffer)
                self._buffer = ""
                break

            # 正文還沒開始：開頭的空白先保留，看看接下來是不是思考標籤
            stripped = self._buffer.lstrip()
            matched = False
            for start, end in _TAG_PAIRS:
                if stripped.startswith(start):
                    self._buffer = stripped[len(start):]
                    self._in_think = True
                    self._strip_leading = True
                    self._end_tag = end
                    matched = True
                    break
            if matched:
                continue
            if not stripped:
                break  # 只有空白，等下一個 chunk
            if any(start.startswith(stripped) for start, _ in _TAG_PAIRS):
                break  # 可能是標籤的前半段，等下一個 chunk
            self._content_started = True
            content_out.append(stripped if self._had_think else self._buffer)
            self._buffer = ""
            break

        return "".join(reasoning_out), "".join(content_out)

    def flush(self) -> Tuple[str, str]:
        """
        串流結束：剩下的內容依目前狀態歸類（思考沒結束就當思考，否則當正文）。
        思考標籤一直沒結束時 ended_in_think=True，呼叫端可決定把它當成答案（D-055，見 chat.py）。
        """
        rest = self._buffer
        self._buffer = ""
        self.ended_in_think = self._in_think
        if not rest:
            return "", ""
        if self._in_think:
            return rest, ""
        if not self._content_started and not rest.strip():
            return "", ""
        self._content_started = True
        return "", (rest.lstrip() if self._had_think else rest)


def extract_reasoning_delta(delta: Any) -> str:
    """從 delta 取出獨立欄位的思考文字（reasoning_content；保險起見也看 reasoning）。"""
    if delta is None:
        return ""
    getter = getattr(delta, "get", None)
    if not callable(getter):
        return ""
    for field in ("reasoning_content", "reasoning"):
        try:
            value = getter(field)
        except Exception:
            value = None
        if isinstance(value, str) and value:
            return value
    return ""


def build_reasoning_metadata(text: str, duration_ms: Optional[int]) -> Optional[Dict[str, Any]]:
    """要存進回答 metadata.reasoning 的內容；沒有思考內容時回傳 None。"""
    if not text or not text.strip():
        return None
    clean = text.strip()
    truncated = len(clean) > REASONING_STORE_MAX_CHARS
    info: Dict[str, Any] = {
        "text": clean[:REASONING_STORE_MAX_CHARS],
        "chars": len(clean),
        "truncated": truncated,
    }
    if duration_ms is not None:
        info["duration_ms"] = int(duration_ms)
    return info
