from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.api.models import DiscoverModelsRequest, discover_custom_models
from app.core.config import settings
from app.main import app as main_app


def _make_response(status_code: int, json_body=None) -> httpx.Response:
    req = httpx.Request("GET", "http://localhost")
    if json_body is None:
        return httpx.Response(status_code=status_code, request=req)
    return httpx.Response(status_code=status_code, json=json_body, request=req)


async def test_discover_mock_mode_never_connects(monkeypatch):
    """P1-32: LLM_MODE=mock 時，模型探索 API 不得真實連線至任何端點。"""
    monkeypatch.setattr(settings, "LLM_MODE", "mock")
    with patch("app.api.models._make_http_client") as mock_factory:
        data = await discover_custom_models(DiscoverModelsRequest(base_url="http://localhost:1235/v1"))
    mock_factory.assert_not_called()
    assert len(data.models) == 1
    assert data.models[0].id == "mock/local-model"


async def test_discover_lmstudio_running_and_available(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MODE", "live")

    async def fake_get(url, headers=None):
        if url == "http://localhost:1235/api/v0/models":
            return _make_response(
                200,
                {
                    "data": [
                        {"id": "google/gemma-4-12b-qat", "type": "llm", "state": "not-loaded"},
                        {"id": "google/gemma-4-e2b", "type": "llm", "state": "loaded", "publisher": "google"},
                        {"id": "text-embedding-nomic-embed-text-v1.5", "type": "embeddings", "state": "not-loaded"},
                    ]
                },
            )
        if url == "http://localhost:1235/v1/models":
            return _make_response(
                200,
                {
                    "data": [
                        {"id": "google/gemma-4-e2b", "owned_by": "organization_owner"},
                    ]
                },
            )
        return _make_response(404)

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    mock_client.get.side_effect = fake_get

    with patch("app.api.models._make_http_client", return_value=mock_client):
        data = await discover_custom_models(DiscoverModelsRequest(base_url="http://localhost:1235/v1"))

    assert data.base_url == "http://localhost:1235/v1"
    models = data.models
    assert models[0].id == "google/gemma-4-e2b"
    assert models[0].status == "running"
    assert models[0].model_type == "llm"

    ids = [m.id for m in models]
    assert "google/gemma-4-12b-qat" in ids
    assert models[-1].id == "text-embedding-nomic-embed-text-v1.5"
    assert models[-1].model_type == "embeddings"


async def test_discover_ollama_running_ps_and_tags(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MODE", "live")

    async def fake_get(url, headers=None):
        if url == "http://127.0.0.1:11434/api/ps":
            return _make_response(200, {"models": [{"name": "qwen2.5:14b", "model": "qwen2.5:14b"}]})
        if url == "http://127.0.0.1:11434/api/tags":
            return _make_response(
                200,
                {
                    "models": [
                        {"name": "llama3.3:latest", "model": "llama3.3:latest"},
                        {"name": "qwen2.5:14b", "model": "qwen2.5:14b"},
                    ]
                },
            )
        if url == "http://127.0.0.1:11434/v1/models":
            return _make_response(200, {"data": [{"id": "qwen2.5:14b"}]})
        return _make_response(404)

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    mock_client.get.side_effect = fake_get

    with patch("app.api.models._make_http_client", return_value=mock_client):
        data = await discover_custom_models(DiscoverModelsRequest(base_url="http://127.0.0.1:11434/v1"))

    models = data.models
    assert models[0].id == "qwen2.5:14b"
    assert models[0].status == "running"
    assert models[1].id == "llama3.3:latest"
    assert models[1].status == "available"


async def test_discover_invalid_url_and_unreachable(monkeypatch):
    monkeypatch.setattr(settings, "LLM_MODE", "live")
    assert any(getattr(r, "path", None) == "/api/models/discover" for r in main_app.routes)

    with pytest.raises(HTTPException) as bad_exc:
        await discover_custom_models(DiscoverModelsRequest(base_url="not-a-url"))
    assert bad_exc.value.status_code == 400

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = None
    mock_client.get.side_effect = httpx.ConnectError("Connection refused")

    with patch("app.api.models._make_http_client", return_value=mock_client):
        with pytest.raises(HTTPException) as conn_exc:
            await discover_custom_models(DiscoverModelsRequest(base_url="http://localhost:1235/v1"))
    assert conn_exc.value.status_code == 502
