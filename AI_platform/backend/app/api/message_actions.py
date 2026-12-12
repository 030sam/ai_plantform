"""
D-048：換模型重跑、重新生成、編輯訊息、選擇後續上下文（PO 2026-12-02 核准）

- POST /api/conversations/{conv_id}/messages/{message_id}/rerun           用另一個（或同一個）模型再回答一次，與原本的並排
- POST /api/conversations/{conv_id}/messages/{message_id}/regenerate      用同一個模型重新回答，取代這一份（舊的隱藏保留）
- POST /api/conversations/{conv_id}/messages/{message_id}/edit            編輯使用者訊息，之後的訊息全部隱藏保留，再產生新回答
- POST /api/conversations/{conv_id}/messages/{message_id}/use-as-context  這一份回答設為後續對話的上下文

前三個都回傳 SSE，事件格式與 /chat 完全相同（meta / delta / usage / warning / error / done），
額度預檢、Rate Limit、階梯價同意、圖片檢查、用量紀錄、斷線取消都走 chat.start_chat_turn。
所有檢查通過後才會寫入資料庫；被擋時不改任何資料、不呼叫模型。
被取代的訊息不刪除，只在 metadata.hidden 標記（PO 決定：隱藏但保留在資料庫）。
D-050：原本的問題有開網頁搜尋時，重跑／重新生成／編輯會用同樣方式再搜尋一次（多用一次 Tavily 額度），
因為搜尋結果不存進資料庫（#22），沒辦法沿用上一次的結果。
"""
import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import (
    WebSearchOptions,
    WebSearchPlan,
    _chat_error,
    ensure_conversation_idle,
    load_context_rows,
    message_text,
    resolve_key_and_base_url,
    resolve_web_search_plan,
    start_chat_turn,
    validate_stored_image_blocks,
)
from app.core.database import get_db
from app.models.api_keys import APIKey
from app.models.conversations import Conversation
from app.models.messages import Message
from app.services.answer_groups import (
    CONTEXT_ANSWER_KEY,
    HIDDEN_KEY,
    MAX_ANSWERS_PER_QUESTION,
    RERUN_OF_KEY,
    group_root_id,
    hidden_marker,
    is_hidden,
    is_usable_answer,
)

router = APIRouter(prefix="/api/conversations", tags=["Message actions"])

MAX_EDIT_TEXT_LENGTH = 100_000


class AnswerRunRequest(BaseModel):
    """重跑／重新生成共用。重新生成一律用原本那份回答的模型，model 可省略。"""
    model: Optional[str] = Field(None, max_length=255)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    api_key_id: Optional[int] = None
    base_url: Optional[str] = Field(None, max_length=2048)
    scenario: Optional[str] = "normal"  # 測試用：normal | 429 | mid_error
    confirm_tiered_pricing: bool = False
    # D-050：原本的問題有搜尋時會自動再搜尋；這裡只用來指定 Tavily 金鑰（或明確要求這次搜尋）
    web_search: Optional[WebSearchOptions] = None
    # D-052：自架 Gemma 4 開啟思考（其他模型忽略）
    thinking: bool = False


class EditRequest(BaseModel):
    text: str = Field(..., max_length=MAX_EDIT_TEXT_LENGTH)
    model: str = Field(..., max_length=255)  # D-067：限制長度，避免超長字串撞到資料庫欄位上限變成 500
    api_key_id: Optional[int] = None
    base_url: Optional[str] = Field(None, max_length=2048)
    mode_id: Optional[int] = None
    scenario: Optional[str] = "normal"
    confirm_tiered_pricing: bool = False
    web_search: Optional[WebSearchOptions] = None
    # D-052：自架 Gemma 4 開啟思考（其他模型忽略）
    thinking: bool = False


class UseAsContextResponse(BaseModel):
    root_id: int
    context_answer_id: int


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _has_file_block(blocks: Any) -> bool:
    return isinstance(blocks, list) and any(isinstance(b, dict) and b.get("type") == "file" for b in blocks)


def _is_image_generation(msg: Optional[Message]) -> bool:
    """D-049：生圖的提示詞與結果要用「生圖」重新產生，不能重跑、重新生成或編輯。"""
    return msg is not None and bool((msg.metadata_ or {}).get("image_generation"))


def _had_web_search(msg: Optional[Message]) -> bool:
    return msg is not None and bool((msg.metadata_ or {}).get("web_search"))


async def _search_plan_for(
    db: AsyncSession,
    question: Optional[Message],
    options: Optional[WebSearchOptions],
    text: str,
    model_name: str,
) -> Optional[WebSearchPlan]:
    """D-050：原本的問題有搜尋（或這次請求明確要求）時再搜尋一次；檢查不通過時什麼都不改。"""
    if not _had_web_search(question) and options is None:
        return None
    if options is None:
        # D-053：沿用原本那次是否「先讓模型整理關鍵字」（D-053 之前的紀錄沒有這個欄位，視為要整理）
        prior = (question.metadata_ or {}).get("web_search") or {}
        options = WebSearchOptions(rewrite_query=prior.get("query_source") != "off")
    return await resolve_web_search_plan(db, options, text, model_name)


async def _all_rows(db: AsyncSession, conv_id: int) -> List[Message]:
    stmt = select(Message).where(Message.conversation_id == conv_id).order_by(Message.id.asc())
    return list((await db.execute(stmt)).scalars().all())


async def _load_conv(db: AsyncSession, conv_id: int, model_name: str) -> Conversation:
    conv = await db.get(Conversation, conv_id)
    if conv is None:
        _chat_error(404, "NOT_FOUND", "對話室不存在", model_name)
    return conv


def _ensure_not_streaming(conv_id: int, model_name: str) -> None:
    """
    D-055：改看記憶體裡「進行中的回答」登記（services/active_turns.py），不再看資料庫 status="streaming"：
    按「停止生成」後收尾還在寫入時，資料庫可能暫時還是 streaming，不該被誤判成忙碌。
    """
    ensure_conversation_idle(conv_id, model_name)


def _find_visible(rows: List[Message], message_id: int) -> Optional[Message]:
    for m in rows:
        if m.id == message_id and not is_hidden(m):
            return m
    return None


def _question_of(rows: List[Message], root_id: int) -> Optional[Message]:
    """組長之前最近的一則使用者訊息（那一組回答在回答的問題）。"""
    question = None
    for m in rows:
        if m.id >= root_id:
            break
        if m.role == "user" and not is_hidden(m):
            question = m
    return question


def _resolve_answer_target(rows: List[Message], message_id: int, model_name: str) -> Tuple[Message, int, Message]:
    """
    重跑／重新生成的共同檢查：回傳（這份回答、組長 id、問題）。
    - 必須是本對話、沒被隱藏的 assistant 回覆
    - 只能是最新一輪（問題之後沒有其他使用者訊息）
    - PDF 功能的回覆要走 PDF 工作區的預估確認（#23），不能從這裡重跑
    """
    target = _find_visible(rows, message_id)
    if target is None or target.role != "assistant":
        _chat_error(404, "NOT_FOUND", "找不到這則回覆", model_name)
    root_id = group_root_id(target)
    question = _question_of(rows, root_id)
    if question is None:
        _chat_error(422, "RERUN_NOT_SUPPORTED", "找不到這則回覆對應的問題，無法重跑", model_name)
    if any(m.role == "user" and not is_hidden(m) and m.id > question.id for m in rows):
        _chat_error(409, "RERUN_NOT_LATEST", "只能重跑最新一輪的回答；較早的回合請用「編輯訊息」", model_name)
    root_msg = next((m for m in rows if m.id == root_id), None)
    if _has_file_block(question.content_blocks) or (root_msg is not None and (root_msg.metadata_ or {}).get("action_id")):
        _chat_error(
            422,
            "RERUN_NOT_SUPPORTED",
            "PDF 功能產生的回覆要在 PDF 工作區重新執行（需要先預估並確認）",
            model_name,
        )
    if _is_image_generation(question) or _is_image_generation(root_msg) or _is_image_generation(target):
        _chat_error(422, "RERUN_NOT_SUPPORTED", "生成的圖片請用輸入列的「生圖」重新產生", model_name)
    return target, root_id, question


def _visible_group_members(rows: List[Message], root_id: int) -> List[Message]:
    return [m for m in rows if m.role == "assistant" and not is_hidden(m) and group_root_id(m) == root_id]


@router.post("/{conv_id}/messages/{message_id}/rerun")
async def rerun_answer(
    conv_id: int,
    message_id: int,
    req_body: AnswerRunRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    model_name = (req_body.model or "").strip()
    if not model_name:
        _chat_error(422, "MODEL_REQUIRED", "請選擇要用來重跑的模型", "")
    conv = await _load_conv(db, conv_id, model_name)
    rows = await _all_rows(db, conv_id)
    _ensure_not_streaming(conv_id, model_name)
    _target, root_id, question = _resolve_answer_target(rows, message_id, model_name)

    answers = [m for m in _visible_group_members(rows, root_id) if m.status != "failed"]
    if len(answers) >= MAX_ANSWERS_PER_QUESTION:
        _chat_error(
            409,
            "RERUN_LIMIT",
            f"同一個問題最多 {MAX_ANSWERS_PER_QUESTION} 份回答，請用「重新生成」取代其中一份",
            model_name,
            {"max_answers": MAX_ANSWERS_PER_QUESTION},
        )

    key_obj, effective_base_url = await resolve_key_and_base_url(db, req_body.api_key_id, req_body.base_url)
    current_blocks = list(question.content_blocks or [])
    image_attachments = await validate_stored_image_blocks(db, conv_id, current_blocks, model_name, effective_base_url)
    history_rows = await load_context_rows(db, conv_id, before_id=question.id)
    web_plan = await _search_plan_for(db, question, req_body.web_search, message_text(current_blocks), model_name)
    question_id = question.id

    async def persist(key: Optional[APIKey]) -> Tuple[int, int]:
        asst = Message(
            conversation_id=conv_id,
            role="assistant",
            status="streaming",
            content_blocks=[{"type": "text", "text": ""}],
            api_key_id=key.id if key else None,
            model=model_name,
            metadata_={RERUN_OF_KEY: root_id},
            created_at=_now(),
        )
        db.add(asst)
        # D-065：有新回答就更新對話時間（左側清單排序）
        conv.updated_at = _now()
        await db.commit()
        await db.refresh(asst)
        return question_id, asst.id

    return await start_chat_turn(
        request=request,
        db=db,
        conv=conv,
        key_obj=key_obj,
        effective_base_url=effective_base_url,
        model_name=model_name,
        mode_id=None,
        scenario=req_body.scenario,
        confirm_tiered_pricing=req_body.confirm_tiered_pricing,
        history_rows=history_rows,
        current_user_blocks=current_blocks,
        image_attachments=image_attachments,
        persist=persist,
        web_search=web_plan,
        thinking=req_body.thinking,
    )


@router.post("/{conv_id}/messages/{message_id}/regenerate")
async def regenerate_answer(
    conv_id: int,
    message_id: int,
    req_body: AnswerRunRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    model_name = (req_body.model or "").strip()
    conv = await _load_conv(db, conv_id, model_name)
    rows = await _all_rows(db, conv_id)
    _ensure_not_streaming(conv_id, model_name)
    target, root_id, question = _resolve_answer_target(rows, message_id, model_name)
    model_name = (target.model or req_body.model or "").strip()
    if not model_name:
        _chat_error(422, "MODEL_REQUIRED", "這則回覆沒有記錄模型，請改用「換模型再跑」", "")

    key_obj, effective_base_url = await resolve_key_and_base_url(db, req_body.api_key_id, req_body.base_url)
    current_blocks = list(question.content_blocks or [])
    image_attachments = await validate_stored_image_blocks(db, conv_id, current_blocks, model_name, effective_base_url)
    history_rows = await load_context_rows(db, conv_id, before_id=question.id)
    web_plan = await _search_plan_for(db, question, req_body.web_search, message_text(current_blocks), model_name)
    question_id = question.id
    target_id = target.id

    async def persist(key: Optional[APIKey]) -> Tuple[int, int]:
        old = await db.get(Message, target_id)
        root = await db.get(Message, root_id)
        # 新回答一律掛在原本的組長下（組長本身被取代時，它隱藏後仍當作這組的錨點）
        asst = Message(
            conversation_id=conv_id,
            role="assistant",
            status="streaming",
            content_blocks=[{"type": "text", "text": ""}],
            api_key_id=key.id if key else None,
            model=model_name,
            metadata_={RERUN_OF_KEY: root_id},
            created_at=_now(),
        )
        db.add(asst)
        await db.flush()

        # 被取代的這份原本就是後續上下文（使用者選的，或預設的組長）→ 改由新的這份接手
        root_meta = dict(root.metadata_ or {}) if root is not None else {}
        chosen = root_meta.get(CONTEXT_ANSWER_KEY)
        if root is not None and (chosen == target_id or (chosen is None and target_id == root_id)):
            root_meta[CONTEXT_ANSWER_KEY] = asst.id
            root.metadata_ = root_meta

        old_meta = dict(old.metadata_ or {}) if old is not None and old.id != root_id else root_meta
        old_meta[HIDDEN_KEY] = hidden_marker("regenerate", asst.id, _now().isoformat())
        if old is not None:
            old.metadata_ = old_meta
        conv.updated_at = _now()  # D-065
        await db.commit()
        await db.refresh(asst)
        return question_id, asst.id

    return await start_chat_turn(
        request=request,
        db=db,
        conv=conv,
        key_obj=key_obj,
        effective_base_url=effective_base_url,
        model_name=model_name,
        mode_id=None,
        scenario=req_body.scenario,
        confirm_tiered_pricing=req_body.confirm_tiered_pricing,
        history_rows=history_rows,
        current_user_blocks=current_blocks,
        image_attachments=image_attachments,
        persist=persist,
        web_search=web_plan,
        thinking=req_body.thinking,
    )


@router.post("/{conv_id}/messages/{message_id}/edit")
async def edit_user_message(
    conv_id: int,
    message_id: int,
    req_body: EditRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    model_name = req_body.model.strip()
    conv = await _load_conv(db, conv_id, model_name)
    rows = await _all_rows(db, conv_id)
    _ensure_not_streaming(conv_id, model_name)

    target = _find_visible(rows, message_id)
    if target is None or target.role != "user":
        _chat_error(404, "NOT_FOUND", "找不到這則訊息", model_name)
    old_blocks = list(target.content_blocks or [])
    if _has_file_block(old_blocks):
        _chat_error(422, "EDIT_NOT_SUPPORTED", "PDF 功能送出的訊息不能編輯，請在 PDF 工作區重新執行", model_name)
    if _is_image_generation(target):
        _chat_error(422, "EDIT_NOT_SUPPORTED", "生圖的提示詞不能編輯，請用輸入列的「生圖」重新產生", model_name)

    # 圖片保留，只換文字
    image_blocks = [b for b in old_blocks if isinstance(b, dict) and b.get("type") == "image"]
    new_text = req_body.text.strip()
    if not new_text and not image_blocks:
        _chat_error(422, "EDIT_EMPTY", "訊息不能是空的", model_name)
    new_blocks: List[Dict[str, Any]] = ([{"type": "text", "text": new_text}] if new_text else []) + image_blocks

    key_obj, effective_base_url = await resolve_key_and_base_url(db, req_body.api_key_id, req_body.base_url)
    image_attachments = await validate_stored_image_blocks(db, conv_id, new_blocks, model_name, effective_base_url)
    history_rows = await load_context_rows(db, conv_id, before_id=target.id)
    web_plan = await _search_plan_for(db, target, req_body.web_search, new_text, model_name)
    target_id = target.id
    forget_ids = [m.id for m in rows if m.id >= target_id and not is_hidden(m)]

    async def persist(key: Optional[APIKey]) -> Tuple[int, int]:
        user_msg = Message(
            conversation_id=conv_id,
            role="user",
            status="completed",
            content_blocks=new_blocks,
            api_key_id=key.id if key else None,
            model=model_name,
            metadata_={"edited_from": target_id},
            created_at=_now(),
        )
        asst = Message(
            conversation_id=conv_id,
            role="assistant",
            status="streaming",
            content_blocks=[{"type": "text", "text": ""}],
            api_key_id=key.id if key else None,
            model=model_name,
            created_at=_now(),
        )
        db.add_all([user_msg, asst])
        await db.flush()

        # 原本那則與之後的訊息全部隱藏保留（PO 決定），不刪除
        marker = hidden_marker("edit", user_msg.id, _now().isoformat())
        for m in await _all_rows(db, conv_id):
            if m.id in forget_ids:
                meta = dict(m.metadata_ or {})
                meta[HIDDEN_KEY] = marker
                m.metadata_ = meta
        # D-065：只改原本屬於被編輯那則（或還沒歸屬）的圖片；去重拿到的其他訊息圖片保留原本歸屬
        for att in image_attachments:
            if att.message_id is None or att.message_id == target_id:
                att.message_id = user_msg.id
        conv.updated_at = _now()  # D-065
        await db.commit()
        await db.refresh(user_msg)
        await db.refresh(asst)
        return user_msg.id, asst.id

    return await start_chat_turn(
        request=request,
        db=db,
        conv=conv,
        key_obj=key_obj,
        effective_base_url=effective_base_url,
        model_name=model_name,
        mode_id=req_body.mode_id,
        scenario=req_body.scenario,
        confirm_tiered_pricing=req_body.confirm_tiered_pricing,
        history_rows=history_rows,
        current_user_blocks=new_blocks,
        image_attachments=image_attachments,
        persist=persist,
        web_search=web_plan,
        thinking=req_body.thinking,
    )


@router.post("/{conv_id}/messages/{message_id}/use-as-context", response_model=UseAsContextResponse)
async def use_answer_as_context(conv_id: int, message_id: int, db: AsyncSession = Depends(get_db)):
    """這一份回答設為後續對話的上下文（不呼叫模型）。"""
    rows = await _all_rows(db, conv_id)
    target = _find_visible(rows, message_id)
    if target is None or target.role != "assistant":
        _chat_error(404, "NOT_FOUND", "找不到這則回覆", "")
    if not is_usable_answer(target):
        _chat_error(422, "ANSWER_NOT_USABLE", "失敗或空白的回答不能當後續的上下文", target.model or "")
    root_id = group_root_id(target)
    root = next((m for m in rows if m.id == root_id), None)
    if root is None:
        _chat_error(404, "NOT_FOUND", "找不到這組回答", target.model or "")
    meta = dict(root.metadata_ or {})
    meta[CONTEXT_ANSWER_KEY] = target.id
    root.metadata_ = meta
    await db.commit()
    return UseAsContextResponse(root_id=root_id, context_answer_id=target.id)
