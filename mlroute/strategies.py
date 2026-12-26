"""推理策略。新增策略：寫一個 async function 並登記到 STRATEGIES。
規則：prompt 只能使用 case.prompt、language 與 verification_type，不得放入任何標準答案欄位。
classifier_route 不在這裡：它重用 baseline 與 always_translate 的輸出，見 pipeline.py。"""
import json
import time
from pathlib import Path
from .contracts import Case, Job, Prediction
from .textutil import code_block, without_blocks

PROMPTS = json.loads((Path(__file__).parent.parent / "prompts.json").read_text(encoding="utf-8"))


class Ctx:
    def __init__(self, client, model, case: Case, seed: int):
        self.client, self.model, self.case, self.seed = client, model, case, seed
        self.p = PROMPTS[case.language]
        self.calls = self.tin = self.tout = 0
        self.truncated, self.extra = False, {}

    async def ask(self, user, strategy, role="aux", temperature=0.0, k=0, system=None):
        out = await self.client.complete(
            self.model, [{"role": "system", "content": system or self.p["system"]}, {"role": "user", "content": user}],
            temperature=temperature, seed=self.seed * 100 + k,
            max_tokens=2048 if self.case.language not in ("zh-TW", "en") else 1024,
            meta={"role": role, "case": self.case, "strategy": strategy})
        self.calls += 1
        self.tin += out.tokens_in
        self.tout += out.tokens_out
        self.truncated |= out.truncated
        return out.text

    @property
    def native(self):
        return f"{self.case.prompt}\n\n{self.p[self.case.verification_type]}"


async def baseline(c: Ctx):
    """母語作答。"""
    return await c.ask(c.native, "baseline", "solve")


async def resample_control(c: Ctx):
    """同一 prompt 以溫度 0.7 重抽，只用來估計「重問一次就碰巧變對」的比例。
    它的溫度與其他策略不同，因此不可當作計算增益的基準。"""
    return await c.ask(c.native, "baseline", "solve", temperature=0.7, k=1)


EN_TASK = {
    "exact": PROMPTS["en"]["exact"],
    "rubric": "Answer in English, in at most 150 words. Explain what is actually meant in this situation. Do not write code.",
    "code": "Give exactly one complete ```python code block with the required function name, followed by a short explanation in English.",
}


async def always_translate(c: Ctx):
    """先由受測模型自己翻成英文再解題。數學直接以英文結尾，其餘把說明改寫回繁中。"""
    kind, system = c.case.verification_type, PROMPTS["en"]["system"]
    en = await c.ask("Translate the text below into English. Do not answer or solve it, do not summarize it, and do not leave anything out. "
                     "Copy function names, code, examples and numbers exactly.\n\n<text>\n"
                     f"{c.case.prompt}\n</text>\n\nOutput only the English translation.", "always_translate", system="You are a professional translator.")
    c.extra["translated_question"] = en
    sol = await c.ask(f"{en}\n\n{EN_TASK[kind]}", "always_translate", "solve" if kind == "exact" else "aux", k=1, system=system)
    c.extra["translated_response"] = sol
    if kind == "exact":
        return sol
    code = code_block(sol) if kind == "code" else None
    text = without_blocks(sol).strip() if code else sol
    back = await c.ask(f"請把 <text> 內的英文翻譯成繁體中文（台灣用語）。只輸出譯文，不要增加內容，也不要寫程式碼。函式名稱與英文術語保留原文。\n\n<text>\n{text}\n</text>",
                       "always_translate", "solve", k=2)
    # 程式碼由程式原樣保留，不讓模型重抄，避免把「抄錯」算成「翻譯有害」
    return f"```python\n{code.rstrip()}\n```\n\n{back}" if code else back


async def glossary_anchor(c: Ctx):
    """先抽出關鍵詞與語境意思，再帶著詞彙表用母語作答。"""
    g = await c.ask(f"{c.p['glossary']}\n\n{c.case.prompt}", "glossary_anchor")
    return await c.ask(c.p["anchored"].replace("{glossary}", g).replace("{question}", c.native), "glossary_anchor", "solve", k=1)


STRATEGIES = {f.__name__: f for f in (baseline, resample_control, always_translate, glossary_anchor)}


async def run_job(client, job: Job, case: Case) -> dict:
    t, ctx = time.perf_counter(), Ctx(client, job.model, case, job.seed)
    ans = await STRATEGIES[job.strategy](ctx)
    return Prediction(key=job.key, job=job, answer=ans, calls=ctx.calls, tokens_in=ctx.tin, tokens_out=ctx.tout,
                      latency_s=time.perf_counter() - t, truncated=ctx.truncated, extra=ctx.extra).model_dump()
