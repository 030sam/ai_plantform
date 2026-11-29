"""
D-032：LiteLLM 升級至 1.109.3 後的 Gemini 串流解析回歸測試。

舊版（1.55.x）由 app/services/llm_patches.py 以 monkeypatch 修正；新版上游已內建修正，
本檔改為直接驗證「上游行為」仍符合本專案需求。全部為本機假資料，不發出任何網路請求（硬性規範 #14）。

若日後升級 LiteLLM 導致本檔失敗，代表上游內部結構或行為又改變，需重新評估（見 D-032）。
"""
import json
from types import SimpleNamespace

import pytest
from litellm.llms.vertex_ai.common_utils import VertexAIError
from litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini import (
    ModelResponseIterator,
)

from app.services.llm_patches import apply_gemini_stream_chunk_patch


def _fake_logging_obj():
    # 新版 ModelResponseIterator 需要 logging_obj；只用到 optional_params / litellm_params
    return SimpleNamespace(optional_params={}, litellm_params={})


def _make_iterator(lines, sync_stream=False):
    return ModelResponseIterator(
        streaming_response=lines,
        sync_stream=sync_stream,
        logging_obj=_fake_logging_obj(),
    )


def _text_of(chunk) -> str:
    """從 ModelResponseStream 取出文字；None 或無內容時回傳空字串。"""
    if chunk is None:
        return ""
    choices = getattr(chunk, "choices", None) or []
    if not choices:
        return ""
    delta = getattr(choices[0], "delta", None)
    return (getattr(delta, "content", None) or "") if delta is not None else ""


async def _async_lines(lines):
    for line in lines:
        yield line


def test_compat_check_detects_upstream_fix():
    """llm_patches 不再修改 LiteLLM，只確認上游修正存在。"""
    assert apply_gemini_stream_chunk_patch() is True
    assert not hasattr(ModelResponseIterator, "_ai_platform_stream_patched")


@pytest.mark.asyncio
async def test_midstream_multiline_json_chunk_after_valid_chunk():
    """第一個 chunk 正常後，串流中段出現跨行 JSON 不得拋出解析錯誤。"""
    lines = [
        'data: {"candidates": [{"content": {"parts": [{"text": "Hello"}]}}]}',
        "",
        "data: {",
        'data:   "candidates": [',
        'data:     {"content": {"parts": [{"text": " World"}]}}',
        "data:   ]",
        "data: }",
        "",
    ]
    iterator = _make_iterator(_async_lines(lines))
    texts = [_text_of(chunk) async for chunk in iterator]
    assert "".join(texts) == "Hello World"


@pytest.mark.asyncio
async def test_preserve_data_prefix_inside_response_text():
    """只去除 SSE 行首的 `data:`，模型輸出文字中的 `data:` 不會被誤刪。"""
    payload = {
        "candidates": [
            {"content": {"parts": [{"text": "Use SSE format: data: {\"ok\": true}"}]}}
        ]
    }
    lines = [f"data: {json.dumps(payload)}", ""]
    iterator = _make_iterator(_async_lines(lines))
    texts = [t for t in [_text_of(chunk) async for chunk in iterator] if t]
    assert texts == ['Use SSE format: data: {"ok": true}']


@pytest.mark.asyncio
async def test_midstream_multiline_error_raises_vertex_ai_error():
    """HTTP 200 串流中途夾帶多行 JSON 錯誤物件時，應拋出 VertexAIError（保留 429 狀態碼）。"""
    lines = [
        'data: {"candidates": [{"content": {"parts": [{"text": "Part 1"}]}}]}',
        "{",
        '  "error": {',
        '    "code": 429,',
        '    "message": "Resource has been exhausted",',
        '    "status": "RESOURCE_EXHAUSTED"',
        "  }",
        "}",
    ]
    iterator = _make_iterator(_async_lines(lines))
    texts = []
    with pytest.raises(VertexAIError) as exc_info:
        async for chunk in iterator:
            t = _text_of(chunk)
            if t:
                texts.append(t)

    assert texts == ["Part 1"]
    assert exc_info.value.status_code == 429
    assert "RESOURCE_EXHAUSTED" in exc_info.value.message


def test_sync_iterator_multiline_json():
    """同步 __next__ 路徑亦支援多行 JSON。"""
    lines = [
        'data: {"candidates": [{"content": {"parts": [{"text": "Sync1"}]}}]}',
        "data: {",
        'data:   "candidates": [{"content": {"parts": [{"text": "Sync2"}]}}]',
        "data: }",
    ]
    iterator = _make_iterator(iter(lines), sync_stream=True)
    texts = [_text_of(chunk) for chunk in iterator]
    assert "".join(texts) == "Sync1Sync2"
