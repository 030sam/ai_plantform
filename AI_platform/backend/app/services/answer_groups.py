"""
D-048：同一個問題的多份回答（換模型重跑）與後續上下文的選擇。

資料只存在既有的 messages.metadata（不新增資料表或欄位）：
- 重跑出來的回答：metadata.rerun_of = 原本那份回答（組長）的 id
- 組長：metadata.context_answer_id = 使用者按「後續用這份」選的回答 id（沒有就用組長）
- 被「編輯訊息」或「重新生成」取代的訊息：metadata.hidden = {action, by_message_id, at}，
  PO 決定隱藏但保留在資料庫（D-048）：畫面不顯示、不送模型、不算在回答數量內

MessageNormalizer 會把連續的 assistant 訊息合併，所以送模型前一定要先經過 filter_context_rows，
每組只留一份回答，避免多份回答被合併送出。
"""
from typing import Any, Dict, Iterable, List, Optional, Sequence

RERUN_OF_KEY = "rerun_of"
HIDDEN_KEY = "hidden"
CONTEXT_ANSWER_KEY = "context_answer_id"
# 一個問題最多幾份回答（原本那份＋重跑 3 次），失敗的不算
MAX_ANSWERS_PER_QUESTION = 4


def _meta(msg: Any) -> Dict[str, Any]:
    meta = getattr(msg, "metadata_", None)
    return meta if isinstance(meta, dict) else {}


def is_hidden(msg: Any) -> bool:
    return bool(_meta(msg).get(HIDDEN_KEY))


def visible_rows(rows: Iterable[Any]) -> List[Any]:
    return [m for m in rows if not is_hidden(m)]


def hidden_marker(action: str, by_message_id: Optional[int], at_iso: str) -> Dict[str, Any]:
    return {"action": action, "by_message_id": by_message_id, "at": at_iso}


def rerun_root_id(msg: Any) -> Optional[int]:
    """重跑回答指向的組長 id；不是重跑回答就回傳 None。"""
    val = _meta(msg).get(RERUN_OF_KEY)
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    return None


def group_root_id(msg: Any) -> int:
    root = rerun_root_id(msg)
    return root if root is not None else int(msg.id)


def blocks_text(blocks: Any) -> str:
    if not isinstance(blocks, list):
        return ""
    return "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def is_usable_answer(msg: Any) -> bool:
    """可以當後續上下文的回答：已完成，或中止但有文字。"""
    if getattr(msg, "role", None) != "assistant":
        return False
    status = getattr(msg, "status", None)
    if status not in ("completed", "aborted"):
        return False
    return bool(blocks_text(getattr(msg, "content_blocks", None)).strip())


def choose_context_answer(root: Optional[Any], members: Sequence[Any]) -> Optional[int]:
    """
    一組回答裡選出後續要送給模型的那一份：
    1. 使用者選的（組長 metadata.context_answer_id）且可用
    2. 組長本身可用
    3. 第一份可用的重跑回答（例如原本那份 429 失敗、重跑成功）
    4. 都不可用就回傳最早那份（Normalizer 會把失敗的濾掉）
    """
    if not members:
        return None
    by_id = {int(m.id): m for m in members}
    if root is not None:
        chosen = _meta(root).get(CONTEXT_ANSWER_KEY)
        if isinstance(chosen, int) and not isinstance(chosen, bool) and chosen in by_id and is_usable_answer(by_id[chosen]):
            return chosen
        if int(root.id) in by_id and is_usable_answer(root):
            return int(root.id)
    for m in sorted(members, key=lambda x: int(x.id)):
        if is_usable_answer(m):
            return int(m.id)
    return int(min(by_id))


def group_members(rows: Iterable[Any]) -> Dict[int, List[Any]]:
    groups: Dict[int, List[Any]] = {}
    for m in rows:
        if getattr(m, "role", None) == "assistant":
            groups.setdefault(group_root_id(m), []).append(m)
    return groups


def context_answer_ids(rows: Sequence[Any]) -> set:
    """每組回答中被選為後續上下文的那一份的 id（給畫面標示「後續用這份」）。rows 要含隱藏的訊息。"""
    return {int(m.id) for m in filter_context_rows(rows) if getattr(m, "role", None) == "assistant"}


def filter_context_rows(rows: Sequence[Any]) -> List[Any]:
    """
    去掉隱藏的訊息後，每組回答只留被選為後續上下文的那一份；其他訊息原樣保留（順序不變）。
    rows 要傳入完整清單（含隱藏的）：組長被隱藏時仍要讀它記錄的 context_answer_id。
    """
    by_id = {int(m.id): m for m in rows}
    rows = visible_rows(rows)
    chosen: Dict[int, Optional[int]] = {}
    for root_id, members in group_members(rows).items():
        chosen[root_id] = choose_context_answer(by_id.get(root_id), members)
    out: List[Any] = []
    for m in rows:
        if getattr(m, "role", None) == "assistant" and chosen.get(group_root_id(m)) != int(m.id):
            continue
        out.append(m)
    return out
