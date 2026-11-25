import json
import pytest
from litellm.llms.vertex_ai.common_utils import VertexAIError
from litellm.llms.vertex_ai.gemini.vertex_and_google_ai_studio_gemini import (
    ModelResponseIterator,
)

from app.services.llm_patches import apply_gemini_stream_chunk_patch


@pytest.fixture(autouse=True)
def _enable_patch():
    assert apply_gemini_stream_chunk_patch() is True


async def _async_lines(lines):
    for line in lines:
        yield line


@pytest.mark.asyncio
async def test_midstream_multiline_json_chunk_after_valid_chunk():
    """
    重現並驗證修正：
    第一個 chunk 為單行合法 JSON (`sent_first_chunk` 變為 True) 後，
    後續 chunk 出現跨行 JSON（起始行僅有 `{`）不得拋出 JSONDecodeError。
    """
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

    iterator = ModelResponseIterator(
        streaming_response=_async_lines(lines), sync_stream=False
    )
    texts = []
    async for parsed in iterator:
        if parsed["text"]:
            texts.append(parsed["text"])

    assert "".join(texts) == "Hello World"


@pytest.mark.asyncio
async def test_preserve_data_prefix_inside_response_text():
    """確保僅去除 SSE 行首的 `data:`，模型輸出文字中的 `data:` 不會被誤刪。"""
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [{"text": "Use SSE format: data: {\"ok\": true}"}]
                }
            }
        ]
    }
    lines = [f"data: {json.dumps(payload)}", ""]

    iterator = ModelResponseIterator(
        streaming_response=_async_lines(lines), sync_stream=False
    )
    texts = [chunk["text"] async for chunk in iterator if chunk["text"]]
    assert texts == ['Use SSE format: data: {"ok": true}']


@pytest.mark.asyncio
async def test_midstream_multiline_error_raises_vertex_ai_error():
    """HTTP 200 串流中途夾帶多行 JSON 錯誤物件時，應正確累積並拋出 VertexAIError。"""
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

    iterator = ModelResponseIterator(
        streaming_response=_async_lines(lines), sync_stream=False
    )
    texts = []
    with pytest.raises(VertexAIError) as exc_info:
        async for parsed in iterator:
            if parsed["text"]:
                texts.append(parsed["text"])

    assert texts == ["Part 1"]
    assert exc_info.value.status_code == 429
    assert "RESOURCE_EXHAUSTED" in exc_info.value.message


@pytest.mark.asyncio
async def test_streaming_json_array_multiline():
    """支援無 alt=sse 情況下的多行 JSON 陣列串流 `[ {...}, {...} ]`。"""
    lines = [
        "[",
        "{",
        '  "candidates": [{"content": {"parts": [{"text": "A"}]}}]',
        "},",
        "{",
        '  "candidates": [{"content": {"parts": [{"text": "B"}]}}]',
        "}",
        "]",
    ]

    iterator = ModelResponseIterator(
        streaming_response=_async_lines(lines), sync_stream=False
    )
    texts = [chunk["text"] async for chunk in iterator if chunk["text"]]
    assert "".join(texts) == "AB"


@pytest.mark.asyncio
async def test_trailing_incomplete_json_raises_runtime_error():
    """串流在未閉合的 JSON 中途斷線時，結束時應明確回報解析錯誤。"""
    lines = [
        'data: {"candidates": [{"content": {"parts": [{"text": "Start"}]}}]}',
        "{",
        '  "candidates": [',
    ]

    iterator = ModelResponseIterator(
        streaming_response=_async_lines(lines), sync_stream=False
    )
    with pytest.raises(RuntimeError, match="Error parsing chunk"):
        async for _ in iterator:
            pass


def test_sync_iterator_multiline_json():
    """同步 __next__ 路徑亦套用相同的多行 JSON 容錯。"""
    lines = [
        'data: {"candidates": [{"content": {"parts": [{"text": "Sync1"}]}}]}',
        "data: {",
        'data:   "candidates": [{"content": {"parts": [{"text": "Sync2"}]}}]',
        "data: }",
    ]
    iterator = ModelResponseIterator(streaming_response=iter(lines), sync_stream=True)
    texts = [chunk["text"] for chunk in iterator if chunk["text"]]
    assert "".join(texts) == "Sync1Sync2"
