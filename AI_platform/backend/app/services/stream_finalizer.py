"""
D-054：串流回覆的收尾（寫入最終狀態與用量）一定要跑完。

問題：使用者按「停止生成」或重新整理頁面時，Starlette（ASGI 2.3，uvicorn 目前用的版本）會取消整個串流 task，
而且 anyio 的取消是「持續性」的：之後在同一個 task 裡的每一次 await 都會再被取消。
原本在 finally 裡 `await asyncio.shield(...)` 只保護裡面的工作，外層的 await 仍會立刻丟出 CancelledError，
後面的收尾根本沒排進去，回覆就一直停在 status="streaming"；之後在這個對話按重新生成／換模型再跑／編輯訊息
都會被判定成 CONVERSATION_BUSY（直到重開後端，啟動清理才把它改成 aborted）。

做法：收尾放在另一個 asyncio task 執行（不屬於被取消的範圍），並保留參照避免被回收；
外層被取消時不再等它，讓它自己跑完。
"""

import asyncio
from typing import Awaitable, Set

_RUNNING_FINALIZERS: Set["asyncio.Future[None]"] = set()


async def run_finalizer(coro: Awaitable[None]) -> None:
    """
    在獨立 task 執行收尾並等它完成。
    外層 task 被取消時會丟出 CancelledError（呼叫端照常處理），但收尾 task 不受影響、會繼續跑完。
    """
    task = asyncio.ensure_future(coro)
    _RUNNING_FINALIZERS.add(task)
    task.add_done_callback(_RUNNING_FINALIZERS.discard)
    await asyncio.shield(task)


async def run_finalizer_in_finally(coro: Awaitable[None]) -> None:
    """finally 區塊專用：外層已被取消時不再等待（收尾仍會在背景跑完），也不讓 CancelledError 蓋掉原本的例外。"""
    try:
        await run_finalizer(coro)
    except asyncio.CancelledError:
        pass


async def run_cleanup(coro: Awaitable[None], cancelled: bool) -> None:
    """
    D-055：非串流端點的 finally 區塊用（整理搜尋關鍵字、網頁搜尋、快捷欄建議、生圖）。
    cancelled=True（外層已被取消，例如後端關閉）：收尾在背景跑完、不等也不吞掉原本的取消；
    否則照常等收尾跑完。
    """
    if cancelled:
        await run_finalizer_in_finally(coro)
    else:
        await run_finalizer(coro)


async def wait_running_finalizers() -> None:
    """等目前所有收尾跑完（測試與關閉後端時用）。"""
    while _RUNNING_FINALIZERS:
        await asyncio.gather(*list(_RUNNING_FINALIZERS), return_exceptions=True)
