"""
LiteLLM 執行時期修補模組

解決 litellm 1.55.x 在解析 Google AI Studio / Vertex AI Gemini 串流回應時的已知問題：
1. `ModelResponseIterator.handle_valid_json_chunk` 僅在第一個 chunk (`sent_first_chunk is False`)
   失敗時才切換為多行 JSON 累積模式 (`accumulated_json`)；一旦進入串流中段，若上游回傳
   多行格式化 JSON（例如 `{\n ...`）、被斷行的 JSON 區塊或中途中斷的 JSON 錯誤物件，
   `json.loads("{")` 會直接拋出 `JSONDecodeError` 並被包裝為 `APIConnectionError`。
2. `_common_chunk_parsing_logic` 原先使用 `chunk.replace("data:", "")` 全文取代，會誤刪模型
   回應文字中包含的 `"data:"` 字串；應僅移除 SSE 行首的 `data:` 前綴。
3. 串流過程中若上游於 HTTP 200 串流內夾帶 `{"error": {...}}` JSON 錯誤物件，原實作會
   靜默忽略或解析失敗；修補後會轉換為 `VertexAIError`，讓 `classify_chat_error` 正確分類。
"""

from __future__ import annotations

import json
from collections import deque
from typing import Any, Deque, Optional, Tuple


def _empty_generic_chunk() -> dict:
    from litellm.types.utils import GenericStreamingChunk

    return GenericStreamingChunk(
        text="",
        is_finished=False,
        finish_reason="",
        usage=None,
        index=0,
        tool_use=None,
    )


def _strip_sse_prefix(line: str) -> Tuple[bool, str]:
    """僅移除行首的 SSE `data:` 前綴，避免破壞 JSON 內容中的 `data:` 文字。"""
    stripped = line.strip()
    if stripped.startswith("data:"):
        return True, stripped[5:].strip()
    return False, stripped


def apply_gemini_stream_chunk_patch() -> bool:
    """
    對 LiteLLM 的 Gemini `ModelResponseIterator` 套用冪等串流解析修補。
    回傳 True 表示本次新套用或已套用成功。
    """
    from litellm.llms.vertex_ai.common_utils import VertexAIError
    from litellm.llms.vertex_ai.gemini import (
        vertex_and_google_ai_studio_gemini as gemini_mod,
    )

    iterator_cls = getattr(gemini_mod, "ModelResponseIterator", None)
    if iterator_cls is None:
        return False

    if getattr(iterator_cls, "_ai_platform_stream_patched", False):
        return True

    orig_init = iterator_cls.__init__
    orig_chunk_parser = iterator_cls.chunk_parser

    def _patched_init(self, streaming_response, sync_stream: bool):
        orig_init(self, streaming_response=streaming_response, sync_stream=sync_stream)
        self._in_json_array = False
        self._pending_chunks: Deque[Any] = deque()

    def _ensure_patch_state(self) -> None:
        if not hasattr(self, "_in_json_array"):
            self._in_json_array = False
        if not hasattr(self, "_pending_chunks"):
            self._pending_chunks = deque()

    def _parse_single_json_obj(self, json_chunk: dict):
        if "error" in json_chunk and "candidates" not in json_chunk:
            err = json_chunk.get("error")
            status_code = 500
            if isinstance(err, dict):
                raw_code = err.get("code")
                if isinstance(raw_code, int) and 400 <= raw_code <= 599:
                    status_code = raw_code
                elif isinstance(raw_code, str) and raw_code.isdigit():
                    parsed_code = int(raw_code)
                    if 400 <= parsed_code <= 599:
                        status_code = parsed_code
            raise VertexAIError(
                status_code=status_code,
                message=json.dumps(json_chunk, ensure_ascii=False),
            )

        self.sent_first_chunk = True

        # 防禦 candidates[0].content.parts 為空串列導致原始 chunk_parser 發生 IndexError
        safe_chunk = json_chunk
        candidates = json_chunk.get("candidates")
        if isinstance(candidates, list) and candidates:
            first_cand = candidates[0]
            if isinstance(first_cand, dict):
                content = first_cand.get("content")
                if isinstance(content, dict) and content.get("parts") == []:
                    safe_chunk = dict(json_chunk)
                    safe_candidates = [dict(c) if isinstance(c, dict) else c for c in candidates]
                    safe_content = dict(content)
                    safe_content.pop("parts", None)
                    safe_candidates[0]["content"] = safe_content
                    safe_chunk["candidates"] = safe_candidates

        return orig_chunk_parser(self, chunk=safe_chunk)

    def _consume_parsed_json(self, parsed: Any):
        _ensure_patch_state(self)
        if isinstance(parsed, dict):
            return _parse_single_json_obj(self, parsed)
        if isinstance(parsed, list):
            chunks = []
            for item in parsed:
                if isinstance(item, dict):
                    chunks.append(_parse_single_json_obj(self, item))
            if not chunks:
                return _empty_generic_chunk()
            for extra in chunks[1:]:
                self._pending_chunks.append(extra)
            return chunks[0]
        raise ValueError(f"Unexpected JSON chunk type: {type(parsed).__name__}")

    def _try_parse_accumulated(self) -> Optional[Any]:
        buf = self.accumulated_json.strip()
        if not buf:
            self.accumulated_json = ""
            self.chunk_type = "valid_json"
            return None

        try:
            parsed = json.loads(buf)
            self.accumulated_json = ""
            self.chunk_type = "valid_json"
            return _consume_parsed_json(self, parsed)
        except json.JSONDecodeError:
            # 若位於 JSON 陣列串流 `[ {...}, {...} ]`，物件結尾常附帶逗號 `},`
            if self._in_json_array and buf.endswith(","):
                try:
                    parsed = json.loads(buf[:-1].strip())
                    self.accumulated_json = ""
                    self.chunk_type = "valid_json"
                    return _consume_parsed_json(self, parsed)
                except json.JSONDecodeError:
                    pass
            return None

    def _patched_common_chunk_parsing_logic(self, chunk: str):
        _ensure_patch_state(self)
        if isinstance(chunk, bytes):
            chunk = chunk.decode("utf-8", errors="replace")

        is_data_line, payload = _strip_sse_prefix(chunk)

        if not self.accumulated_json:
            if not payload:
                return _empty_generic_chunk()

            if payload == "[DONE]":
                return _empty_generic_chunk()

            if not is_data_line and (
                payload.startswith(":")
                or payload.startswith("event:")
                or payload.startswith("id:")
                or payload.startswith("retry:")
            ):
                return _empty_generic_chunk()

            if payload == "[":
                self._in_json_array = True
                return _empty_generic_chunk()

            if self._in_json_array:
                if payload == ",":
                    return _empty_generic_chunk()
                if payload == "]":
                    self._in_json_array = False
                    return _empty_generic_chunk()
                if payload.startswith(","):
                    payload = payload[1:].strip()
                    if not payload:
                        return _empty_generic_chunk()

            # 嘗試單行 JSON 解析（若位於陣列模式且行尾有逗號也一併支援）
            candidate = payload[:-1].strip() if (self._in_json_array and payload.endswith(",")) else payload
            try:
                parsed = json.loads(candidate)
                return _consume_parsed_json(self, parsed)
            except json.JSONDecodeError as e:
                if payload.startswith("{") or payload.startswith("["):
                    self.chunk_type = "accumulated_json"
                    self.accumulated_json = payload + "\n"
                    return _empty_generic_chunk()
                raise e
        else:
            if payload:
                self.accumulated_json += payload + "\n"
            result = _try_parse_accumulated(self)
            if result is not None:
                return result
            return _empty_generic_chunk()

    def _patched_handle_valid_json_chunk(self, chunk: str):
        return _patched_common_chunk_parsing_logic(self, chunk)

    def _patched_handle_accumulated_json_chunk(self, chunk: str):
        _ensure_patch_state(self)
        if isinstance(chunk, bytes):
            chunk = chunk.decode("utf-8", errors="replace")
        _, payload = _strip_sse_prefix(chunk)
        if payload:
            self.accumulated_json += payload + "\n"
        result = _try_parse_accumulated(self)
        if result is not None:
            return result
        return _empty_generic_chunk()

    def _flush_trailing_json(self):
        _ensure_patch_state(self)
        buf = self.accumulated_json.strip()
        if not buf:
            return None
        try:
            parsed = json.loads(buf)
        except json.JSONDecodeError as e:
            if self._in_json_array and buf.endswith(","):
                try:
                    parsed = json.loads(buf[:-1].strip())
                except json.JSONDecodeError:
                    self.accumulated_json = ""
                    raise RuntimeError(
                        f"Error parsing chunk: {e},\nReceived chunk: {buf[:500]}"
                    )
            else:
                self.accumulated_json = ""
                raise RuntimeError(
                    f"Error parsing chunk: {e},\nReceived chunk: {buf[:500]}"
                )
        self.accumulated_json = ""
        self.chunk_type = "valid_json"
        return _consume_parsed_json(self, parsed)

    def _patched_next(self):
        _ensure_patch_state(self)
        if self._pending_chunks:
            return self._pending_chunks.popleft()
        try:
            chunk = self.response_iterator.__next__()
        except StopIteration:
            flushed = _flush_trailing_json(self)
            if flushed is not None:
                return flushed
            raise StopIteration
        except ValueError as e:
            raise RuntimeError(f"Error receiving chunk from stream: {e}")

        try:
            return self._common_chunk_parsing_logic(chunk=chunk)
        except StopIteration:
            raise StopIteration
        except VertexAIError:
            raise
        except ValueError as e:
            raise RuntimeError(f"Error parsing chunk: {e},\nReceived chunk: {chunk}")

    async def _patched_anext(self):
        _ensure_patch_state(self)
        if self._pending_chunks:
            return self._pending_chunks.popleft()
        try:
            chunk = await self.async_response_iterator.__anext__()
        except StopAsyncIteration:
            flushed = _flush_trailing_json(self)
            if flushed is not None:
                return flushed
            raise StopAsyncIteration
        except ValueError as e:
            raise RuntimeError(f"Error receiving chunk from stream: {e}")

        try:
            return self._common_chunk_parsing_logic(chunk=chunk)
        except StopAsyncIteration:
            raise StopAsyncIteration
        except VertexAIError:
            raise
        except ValueError as e:
            raise RuntimeError(f"Error parsing chunk: {e},\nReceived chunk: {chunk}")

    iterator_cls.__init__ = _patched_init
    iterator_cls._common_chunk_parsing_logic = _patched_common_chunk_parsing_logic
    iterator_cls.handle_valid_json_chunk = _patched_handle_valid_json_chunk
    iterator_cls.handle_accumulated_json_chunk = _patched_handle_accumulated_json_chunk
    iterator_cls.__next__ = _patched_next
    iterator_cls.__anext__ = _patched_anext
    iterator_cls._ai_platform_stream_patched = True
    return True
