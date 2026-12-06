"""
D-055：記錄這個後端程序裡「正在進行的回答」，取代用資料庫 status="streaming" 判斷對話忙碌。

為什麼不用資料庫的 status：
- 按「停止生成」後，收尾（D-054）在背景寫入 aborted，前端若在寫完前重新載入或馬上重新生成，資料庫還是 streaming，
  會被誤判成「這個對話還在產生回覆」（409 CONVERSATION_BUSY）。
- 用戶端在串流開始前就斷線時，串流產生器可能根本沒有開始，那則回覆會一直停在 streaming（直到重開後端），
  以資料庫判斷就會一直擋住這個對話。
- /chat 原本完全沒有檢查；整理搜尋關鍵字、搜尋網頁要好幾秒，這段時間連點或開兩個分頁會讓兩個回答交錯。

做法（單一後端程序、只綁本機，記在記憶體即可）：
- claim(conv_id)：開始一輪回答前先登記（檢查、整理關鍵字、搜尋階段）；對話已經有進行中的回答就回 False。
- mark_streaming(conv_id, msg_id)：串流產生器真的開始時登記那則回覆；mark_finished(msg_id)：收尾寫完後移除。
- release(conv_id)：還沒開始串流就失敗（檢查不通過、搜尋失敗等）時釋放。
- 開始前的登記最多保留 PENDING_TTL_SECONDS 秒，避免串流產生器沒有開始時永遠擋住這個對話。
"""

import time
from typing import Dict

# 開始串流前的登記最多保留多久（秒）；超過就當作沒有在進行
PENDING_TTL_SECONDS = 120.0

_pending: Dict[int, float] = {}  # conv_id -> 登記時間（time.monotonic）
_active: Dict[int, int] = {}  # assistant message id -> conv_id（串流中或收尾中）


def _pending_alive(conv_id: int) -> bool:
    started = _pending.get(conv_id)
    if started is None:
        return False
    if time.monotonic() - started > PENDING_TTL_SECONDS:
        _pending.pop(conv_id, None)
        return False
    return True


def is_conversation_busy(conv_id: int) -> bool:
    """這個對話是否有進行中的回答（開始前的檢查階段、串流中或收尾中）。"""
    return _pending_alive(conv_id) or conv_id in _active.values()


def is_message_active(msg_id: int) -> bool:
    """這則回覆是否還在串流或收尾中。"""
    return msg_id in _active


def claim(conv_id: int) -> bool:
    """開始一輪回答前登記；對話已經忙碌時回 False（呼叫端回 409 CONVERSATION_BUSY）。"""
    if is_conversation_busy(conv_id):
        return False
    _pending[conv_id] = time.monotonic()
    return True


def release(conv_id: int) -> None:
    """還沒開始串流就結束（檢查不通過、搜尋失敗、非串流的生圖完成）時釋放登記。"""
    _pending.pop(conv_id, None)


def mark_streaming(conv_id: int, msg_id: int) -> None:
    """串流產生器開始時呼叫：開始前的登記換成這則回覆的登記。"""
    _pending.pop(conv_id, None)
    _active[msg_id] = conv_id


def mark_finished(msg_id: int) -> None:
    """收尾寫完（completed／failed／aborted）後呼叫。"""
    _active.pop(msg_id, None)


def reset() -> None:
    """測試用：清掉所有登記。"""
    _pending.clear()
    _active.clear()
