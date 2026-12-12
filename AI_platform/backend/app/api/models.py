from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.crypto import CryptoService, get_crypto_service
from app.core.database import AsyncSessionLocal
from app.services.keys_repository import BaseUrlOverrideError, KeysRepository, resolve_effective_base_url

router = APIRouter(prefix="/api/models", tags=["Models"])


class DiscoverModelsRequest(BaseModel):
    base_url: str = Field(..., max_length=2048)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    api_key_id: Optional[int] = None


class DiscoveredModelItem(BaseModel):
    id: str
    status: str = "available"  # running | available
    model_type: str = "llm"    # llm | embeddings | unknown
    owned_by: Optional[str] = None
    source: str = "openai"     # lmstudio | ollama | openai


class DiscoverModelsResponse(BaseModel):
    base_url: str
    models: List[DiscoveredModelItem]


def _make_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=3.5)


def _normalize_urls(raw_url: str) -> Dict[str, Any]:
    clean_url = raw_url.strip().rstrip("/")
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="請輸入有效的 http:// 或 https:// 自架 API 位置")

    if clean_url.lower().endswith("/v1"):
        root_url = clean_url[:-3].rstrip("/")
        openai_candidates = [f"{clean_url}/models"]
    else:
        root_url = clean_url
        openai_candidates = [f"{clean_url}/v1/models", f"{clean_url}/models"]

    return {
        "clean_url": clean_url,
        "root_url": root_url,
        "openai_candidates": openai_candidates,
    }


def _merge_discovered_model(
    registry: Dict[str, DiscoveredModelItem],
    ordered_ids: List[str],
    item: DiscoveredModelItem,
) -> None:
    if not item.id:
        return
    existing = registry.get(item.id)
    if existing is None:
        registry[item.id] = item
        ordered_ids.append(item.id)
        return

    # 若新探測來源確認模型目前處於運作中 (loaded / ps)，升級狀態
    if item.status == "running" and existing.status != "running":
        existing.status = "running"
    if existing.model_type == "unknown" and item.model_type != "unknown":
        existing.model_type = item.model_type
    if not existing.owned_by and item.owned_by:
        existing.owned_by = item.owned_by
    if existing.source == "openai" and item.source != "openai":
        existing.source = item.source


def _key_allowed_for_url(key_obj: Any, clean_url: str) -> bool:
    """
    D-065：這把金鑰可不可以送到這個自架網址（不丟例外）。
    沿用 /chat 的 resolve_effective_base_url（P-06）：只有自架類型（custom／openai）且沒綁網址的金鑰，
    或金鑰本身綁的網址與這次相同時才允許；雲端金鑰（gemini／anthropic）與 Tavily 一律不送。
    """
    try:
        effective = resolve_effective_base_url(key_obj, clean_url)
    except BaseUrlOverrideError:
        return False
    return bool(effective) and effective.strip().rstrip("/") == clean_url.strip().rstrip("/")


@router.post("/discover", response_model=DiscoverModelsResponse)
async def discover_custom_models(req: DiscoverModelsRequest):
    """
    探測自架 API 端點（LM Studio / Ollama / vLLM / OpenAI 相容）目前運作中與可用的模型清單。
    """
    urls = _normalize_urls(req.base_url)

    # P1-32 規範檢查：LLM_MODE=mock 時不得真實連線至外部或本機端點
    if settings.LLM_MODE == "mock":
        return DiscoverModelsResponse(
            base_url=urls["clean_url"],
            models=[
                DiscoveredModelItem(
                    id="mock/local-model",
                    status="running",
                    model_type="llm",
                    owned_by="mock",
                    source="openai",
                )
            ],
        )

    headers: Dict[str, str] = {}

    if req.api_key_id is not None:
        try:
            async with AsyncSessionLocal() as db:
                repo = KeysRepository(db)
                key_obj = await repo.get_by_id(req.api_key_id, include_deleted=False)
                # D-050：Tavily 金鑰只用於搜尋，不能送到模型伺服器
                # D-065：金鑰只送到它允許的網址（規則同 /chat，P-06）。前端會帶「目前選的金鑰」，
                # 那可能是 Gemini／Claude 雲端金鑰；原本會把它當 Bearer 送到使用者輸入的任何自架網址，造成金鑰外洩。
                # 不允許時不帶金鑰（照常搜尋，伺服器需要驗證時會回 401 提示）。
                if key_obj is not None and key_obj.encrypted_key and _key_allowed_for_url(key_obj, urls["clean_url"]):
                    decrypted = get_crypto_service().decrypt(key_obj.encrypted_key)
                    if decrypted:
                        headers["Authorization"] = f"Bearer {decrypted}"
        except Exception:
            pass

    registry: Dict[str, DiscoveredModelItem] = {}
    ordered_ids: List[str] = []
    any_http_response = False
    auth_failed = False
    saw_timeout = False
    last_error: Optional[str] = None

    async def safe_get(client: httpx.AsyncClient, url: str) -> Optional[httpx.Response]:
        nonlocal any_http_response, auth_failed, saw_timeout, last_error
        try:
            resp = await client.get(url, headers=headers)
            any_http_response = True
            if resp.status_code in (401, 403):
                auth_failed = True
            return resp
        except httpx.TimeoutException as exc:
            saw_timeout = True
            last_error = str(exc)
            return None
        except httpx.RequestError as exc:
            last_error = str(exc)
            return None

    async with _make_http_client() as client:
        root_url = urls["root_url"]

        # 1. LM Studio 原生端點：可分辨 state == "loaded"（正在記憶體運作）與 "not-loaded"
        lm_resp = await safe_get(client, f"{root_url}/api/v0/models")
        if lm_resp is not None and lm_resp.status_code == 200:
            try:
                payload = lm_resp.json()
                for m in payload.get("data") or []:
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    state = str(m.get("state") or "").lower()
                    m_type = str(m.get("type") or "llm").lower()
                    if "embed" in m_type or "embed" in str(m.get("id")).lower():
                        norm_type = "embeddings"
                    elif m_type in ("llm", "vlm"):
                        norm_type = "llm"
                    else:
                        norm_type = "unknown"
                    _merge_discovered_model(
                        registry,
                        ordered_ids,
                        DiscoveredModelItem(
                            id=str(m["id"]),
                            status="running" if state == "loaded" else "available",
                            model_type=norm_type,
                            owned_by=m.get("publisher") or m.get("owned_by"),
                            source="lmstudio",
                        ),
                    )
            except Exception:
                pass

        # 2. Ollama 原生端點：/api/ps 回傳目前運作中模型，/api/tags 回傳全部已下載模型
        ps_resp = await safe_get(client, f"{root_url}/api/ps")
        if ps_resp is not None and ps_resp.status_code == 200:
            try:
                payload = ps_resp.json()
                for m in payload.get("models") or []:
                    if not isinstance(m, dict):
                        continue
                    model_id = m.get("model") or m.get("name")
                    if model_id:
                        _merge_discovered_model(
                            registry,
                            ordered_ids,
                            DiscoveredModelItem(
                                id=str(model_id),
                                status="running",
                                model_type="embeddings" if "embed" in str(model_id).lower() else "llm",
                                source="ollama",
                            ),
                        )
            except Exception:
                pass

        tags_resp = await safe_get(client, f"{root_url}/api/tags")
        if tags_resp is not None and tags_resp.status_code == 200:
            try:
                payload = tags_resp.json()
                for m in payload.get("models") or []:
                    if not isinstance(m, dict):
                        continue
                    model_id = m.get("model") or m.get("name")
                    if model_id:
                        _merge_discovered_model(
                            registry,
                            ordered_ids,
                            DiscoveredModelItem(
                                id=str(model_id),
                                status="available",
                                model_type="embeddings" if "embed" in str(model_id).lower() else "llm",
                                source="ollama",
                            ),
                        )
            except Exception:
                pass

        # 3. 標準 OpenAI 相容端點：/v1/models 或 /models
        for oa_url in urls["openai_candidates"]:
            oa_resp = await safe_get(client, oa_url)
            if oa_resp is None or oa_resp.status_code != 200:
                continue
            try:
                payload = oa_resp.json()
                data_list = payload.get("data")
                if not isinstance(data_list, list):
                    continue
                for m in data_list:
                    if not isinstance(m, dict) or not m.get("id"):
                        continue
                    mid = str(m["id"])
                    _merge_discovered_model(
                        registry,
                        ordered_ids,
                        DiscoveredModelItem(
                            id=mid,
                            status="available",
                            model_type="embeddings" if "embed" in mid.lower() else "llm",
                            owned_by=m.get("owned_by"),
                            source="openai",
                        ),
                    )
                break
            except Exception:
                continue

    if not any_http_response:
        if saw_timeout:
            raise HTTPException(
                status_code=504,
                detail="連線自架 API 逾時，請確認服務是否正常運作（已遮罩敏感位址資訊）",
            )
        raise HTTPException(
            status_code=502,
            detail="無法連線至自架 API 位置，請確認本機模型服務已啟動且網址與埠號正確",
        )

    if auth_failed and not ordered_ids:
        raise HTTPException(status_code=401, detail="自架 API 需要驗證金鑰，請先設定或選取可用金鑰")

    items = [registry[mid] for mid in ordered_ids]
    # 排序：運作中 (running) 優先，對話模型優先於 embedding 模型
    items.sort(key=lambda x: (0 if x.status == "running" else 1, 1 if x.model_type == "embeddings" else 0))

    return DiscoverModelsResponse(base_url=urls["clean_url"], models=items)
