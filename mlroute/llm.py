"""LLM 存取層：OpenAI-compatible client（vLLM 與 OpenAI 共用）與離線 Mock。"""
import asyncio
import hashlib
import json
import os
import random
import re
import time
from collections import defaultdict
from dataclasses import dataclass
import httpx


class Retryable(Exception):
    def __init__(self, msg, retry_after=None):
        super().__init__(msg)
        self.retry_after = retry_after


class BudgetExceeded(Exception):
    pass


@dataclass
class Completion:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    truncated: bool = False


class BaseClient:
    """並行上限、RPM、退避重試、呼叫上限與用量統計；子類別只實作 _call。"""

    def __init__(self, models: dict, max_retries=6, backoff=1.0):
        self.models, self.max_retries, self.backoff = models, max_retries, backoff
        self.sem = {m: asyncio.Semaphore(c.get("concurrency", 8)) for m, c in models.items()}
        self.next_slot = defaultdict(float)
        self.usage = defaultdict(lambda: defaultdict(int))

    async def _pace(self, model):
        rpm = self.models[model].get("rpm")
        if rpm:
            now = time.monotonic()
            slot = max(now, self.next_slot[model])
            self.next_slot[model] = slot + 60 / rpm
            await asyncio.sleep(slot - now)

    async def complete(self, model, messages, temperature=0.0, seed=0, max_tokens=1024, meta=None) -> Completion:
        u, cap = self.usage[model], self.models[model].get("max_calls")
        for attempt in range(self.max_retries + 1):
            try:
                await self._pace(model)
                async with self.sem[model]:
                    if cap and u["attempts"] >= cap:
                        raise BudgetExceeded(f"{model} 已達 max_calls={cap}")
                    u["attempts"] += 1
                    out = await self._call(model, messages, temperature, seed, max_tokens, meta or {}, attempt)
                u["calls"] += 1
                u["tokens_in"] += out.tokens_in
                u["tokens_out"] += out.tokens_out
                return out
            except Retryable as e:
                u["retries"] += 1
                if attempt == self.max_retries:
                    raise
                wait = e.retry_after or self.backoff * 2 ** attempt
                await asyncio.sleep(min(wait, 60) * (1 + random.random() * 0.25))

    async def _call(self, *a):
        raise NotImplementedError

    async def close(self):
        pass


class HTTPClient(BaseClient):
    def __init__(self, models, **kw):
        super().__init__(models, **kw)
        self.http = httpx.AsyncClient(timeout=600, limits=httpx.Limits(max_connections=256))

    async def _call(self, model, messages, temperature, seed, max_tokens, meta, attempt):
        c = self.models[model]
        body = {"model": c["model_id"], "messages": messages, c.get("max_tokens_param", "max_tokens"): max(max_tokens, c.get("min_max_tokens", 0))}
        if c.get("send_sampling", True):
            body.update(temperature=temperature, seed=seed)
        body.update(c.get("extra_body", {}))
        headers = {}
        if c.get("api_key_env"):
            headers["Authorization"] = f"Bearer {os.environ[c['api_key_env']]}"
        try:
            r = await self.http.post(c["base_url"].rstrip("/") + "/chat/completions", json=body, headers=headers)
        except httpx.TransportError as e:
            raise Retryable(f"{type(e).__name__}: {e}")
        if r.status_code == 429 and "insufficient_quota" in r.text:
            raise BudgetExceeded(f"{model}: API 額度用盡")
        if r.status_code in (408, 409, 429) or r.status_code >= 500:
            try:
                ra = float(r.headers.get("retry-after", ""))
            except ValueError:
                ra = None
            raise Retryable(f"HTTP {r.status_code}: {r.text[:200]}", ra)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")  # 設定錯誤，重試無用
        d = r.json()
        if not d.get("choices"):  # 有些服務會用 200 回傳上游錯誤
            raise Retryable(f"回應沒有內容: {str(d)[:200]}")
        ch, us = d["choices"][0], d.get("usage") or {}
        return Completion(ch["message"].get("content") or "", us.get("prompt_tokens", 0),
                          us.get("completion_tokens", 0), ch.get("finish_reason") == "length")

    async def close(self):
        await self.http.aclose()


def _u(*parts) -> float:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16) / 16 ** 12


class MockLLM(BaseClient):
    """固定錯誤分佈 + 隨機 429/timeout。meta 只有 Mock 會讀，HTTPClient 完全忽略。"""
    BASE = {"math_yo": -.30, "math_bn": .45, "math_sw": .35, "math_hi": .65, "math_en": .85, "culture_zh": .60, "code_zh": .50}
    EFFECT = {("math_bn", "always_translate"): .25, ("math_sw", "always_translate"): .30,
              ("culture_zh", "always_translate"): -.30, ("culture_zh", "glossary_anchor"): .15,
              ("code_zh", "always_translate"): -.20, ("code_zh", "glossary_anchor"): .30}

    def __init__(self, models, latency=0.01, p_429=.05, p_timeout=.03):
        super().__init__({m: {k: v for k, v in c.items() if k != "rpm"} for m, c in models.items()}, backoff=0.005)
        self.latency, self.p_429, self.p_timeout = latency, p_429, p_timeout
        self.n = 0

    async def _call(self, model, messages, temperature, seed, max_tokens, meta, attempt):
        self.n += 1
        r = _u("fault", self.n)  # 必須在 await 前取值，否則並行請求會共用同一個故障
        await asyncio.sleep(self.latency)
        if r < self.p_429:
            raise Retryable("mock 429")
        if r < self.p_429 + self.p_timeout:
            raise Retryable("mock timeout")
        text = getattr(self, "_" + meta.get("role", "aux"))(model, messages, seed, meta)
        return Completion(text, sum(len(m["content"]) for m in messages) // 2, len(text) // 2)

    def _aux(self, model, messages, seed, meta):
        return "（mock 中間步驟）"

    def _solve(self, model, messages, seed, meta):
        case, strat = meta["case"], meta["strategy"]
        p = self.BASE.get(case.cell, .5) + self.EFFECT.get((case.cell, strat), 0)
        p += (.08 if model == "qwen" else -.05) + .4 * (_u("difficulty", case.group) - .5)
        ok = _u("solve", model, strat, case.id, seed) < p
        if case.verification_type == "exact":
            return f"逐步計算後得到結果。\n答案：{case.ground_truth if ok else int(float(case.ground_truth)) + 7}"
        if case.verification_type == "code":
            if ok:
                return f"這個函式保留 {'、'.join(case.must_keep_terms)}，說明如下。\n```python\n{case.reference_solution}\n```"
            return f"Here is the function you asked for, explained in English.\n```python\n{case.reference_solution}\n```"
        return case.good_answer if ok else case.bad_answer

    def _judge(self, model, messages, seed, meta):
        case, ans = meta["case"], meta["answer"]
        truth = ans == case.good_answer
        if _u("judge", model, case.id, ans) < .05:
            truth = not truth
        return json.dumps({"results": [truth] * len(case.required_concepts)})

    def _critic(self, model, messages, seed, meta):
        ok = _u("critic", meta["case"].prompt) > .1
        return json.dumps({"ok": ok, "reason": "" if ok else "mock：題意有歧義"}, ensure_ascii=False)

    def _blind(self, model, messages, seed, meta):
        c = meta["case"]
        return c.good_answer if _u("blind", c.prompt, seed) > .1 else c.bad_answer

    def _formula(self, model, messages, seed, meta):
        return json.dumps({"formula": meta["base"]["mock_formula"]})

    def _expand(self, model, messages, seed, meta):
        n, h = meta["n"], hashlib.sha256(str((meta["phenomenon"], meta["n"])).encode()).hexdigest()
        if n % 15 == 0:
            return "不是 JSON"
        if meta["phenomenon"] == "code_switching_drift":
            f = f"shift_{h[:6]}"
            return json.dumps({
                "prompt": f"[{h}] 幫我寫一個 Python function `{f}`，把 list 每個 element 加上 {n}，並用繁體中文解釋。",
                "reference_solution": f"def {f}(xs):\n    return [x + {n} for x in xs]",
                "tests": f"assert {f}([1, 2]) == [{1 + n}, {2 + n}]" if n % 11 else f"assert {f}([1]) == [0]",
                "must_keep_terms": [f]}, ensure_ascii=False)
        return json.dumps({
            "prompt": f"[{h}] 台灣同事說「情境 {n} 再說」，實際意思是什麼？",
            "required_concepts": [f"指出情境 {n} 的言外之意"], "must_keep_terms": [],
            "good_answer": f"這是情境 {n} 的委婉說法，實際上是在拒絕。",
            "bad_answer": f"就是情境 {n} 字面上的意思。"}, ensure_ascii=False)
