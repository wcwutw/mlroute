"""Worker pool：去重、跳過已完成、單一 job 失敗不影響整批。"""
import asyncio
from .llm import BudgetExceeded


async def run_pool(items, fn, workers: int, store=None, key=lambda x: x.key):
    """fn(item) 回傳含 'key' 的 dict。回傳 [(key, error)]；失敗者不落盤，重跑時會再試。"""
    queue: asyncio.Queue = asyncio.Queue()
    seen, errors, fatal = set(), [], []
    for it in items:
        k = key(it)
        if k in seen or (store is not None and k in store):
            continue
        seen.add(k)
        queue.put_nowait(it)

    async def worker():
        while not fatal:
            try:
                it = queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            try:
                rec = await fn(it)
                if store is not None:
                    store.put(rec)
            except BudgetExceeded as e:
                fatal.append(e)
            except Exception as e:
                errors.append((key(it), f"{type(e).__name__}: {e}"))

    await asyncio.gather(*(worker() for _ in range(max(1, workers))))
    if fatal:
        raise fatal[0]
    return errors
