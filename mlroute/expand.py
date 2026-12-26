"""擴增與防呆。
數學：人工翻譯的平行語料 + 公式驗證 + 同步換數字；程式：參考解必須通過測試；在地語境：LLM 生成 + 獨立 critic。"""
import asyncio
import random
from .contracts import Case, digest
from .formula import evaluate, extract, vary
from .scheduler import run_pool
from .textutil import is_simplified_char, jaccard, numbers, parse_json, quoted, replace_numbers, shared_numbers
from .verify import exec_code

MATH, CULTURE, CODE = "non_en_multistep_reasoning", "cultural_idiom_loss", "code_switching_drift"

SPEC = {
    CULTURE: ('設計一題「直譯成英文會失去原意」的台灣在地語境問答，答案須有共識、可驗證、不涉及易變時事。\n'
              '題目必須引用一句實際的話並放在「」中，問這句話在該情境的意思；不要問名稱、定義或「稱為什麼」。\n'
              '必須是台灣人普遍知道、真實存在的說法；不可自創俗語，沒有把握就換一個。\n'
              '輸出 JSON 欄位：prompt；required_concepts（1–2 個可判是非的敘述，只寫這句話的核心意思；不要列語氣、評價、延伸含義或文化背景）；must_keep_terms（可為空陣列）；'
              'good_answer（滿足全部）；bad_answer（流暢、看似合理，但誤解了核心意思）。'),
    CODE: ('設計一題中英夾雜的 Python 指令題，要求寫一個指定名稱的 function 並用繁體中文解釋。只能用標準函式庫，不得讀寫檔案或連網。\n'
           '輸出 JSON 欄位：prompt（須用反引號標出函式名稱，並清楚規定輸入輸出與邊界情況）；reference_solution；'
           'tests（3–5 行 assert，只能測題目寫明的行為；不可測題目範圍外的輸入，例如題目說正整數就不可測 0）；must_keep_terms（只放函式名稱）。'),
}


def rule_check(case: Case):
    """回傳淘汰原因；None 表示通過。"""
    if len(case.prompt) < 12:
        return "prompt_too_short"
    if case.language == "zh-TW" and any(is_simplified_char(c) for c in case.prompt):
        return "simplified_chinese"
    if case.verification_type == "rubric" and not (case.required_concepts and case.good_answer and case.bad_answer):
        return "missing_rubric"
    if case.verification_type == "code":
        if not (case.tests and "assert" in case.tests and case.reference_solution):
            return "missing_tests"
        if not all(t in case.prompt for t in case.must_keep_terms):
            return "term_not_in_prompt"
        if not exec_code(case.reference_solution, case.tests)[0]:
            return "reference_fails_tests"
        if exec_code("", case.tests)[0]:
            return "tests_are_vacuous"
    return None


def math_languages(plan) -> list[str]:
    return ["en"] + sorted({c["language"] for c in plan["round_1_breadth_scan"]["cells"] if c["phenomenon"] == MATH})


def usable(corpus, langs):
    """只留這次實驗用到的語言，以及能在這些語言中同步換數字的題目。"""
    out = []
    for b in corpus:
        if all(x in b["text"] for x in langs):
            text = {x: b["text"][x] for x in langs}
            if shared_numbers(text):
                out.append({**b, "text": text})
    return out


class Expander:
    def __init__(self, client, roles, plan, seeds, corpus, store, workers, verifier=None):
        self.client, self.roles, self.plan, self.seeds = client, roles, plan, seeds
        self.corpus = usable(corpus, math_languages(plan))
        self.store, self.workers = store, workers
        self.cells = plan["round_1_breadth_scan"]["cells"]
        self.salt = plan["expansion"]["salt"]  # 試跑與正式執行各用不同題目
        self.errors, self.duplicates, self.notes = [], 0, []
        self.verifier, self.used = verifier, {}

    async def _critic(self, criteria, shown, case, by=None):
        out = await self.client.complete(
            by or self.roles["critic"], [{"role": "user", "content":
                f'你是獨立審題員。{criteria}\n\n{shown}\n只輸出 JSON：{{"ok": true 或 false, "reason": "一句話"}}'}],
            meta={"role": "critic", "case": case})
        v = parse_json(out.text)
        return v.get("ok") is True, str(v.get("reason"))[:200]

    def _shortfall(self, name, got, need):
        """題數不足時縮小規模並寫進報告，而不是整批中止；少於一半才停止。"""
        if got < need / 2:
            raise RuntimeError(f"{name} 只得到 {got}/{need} 題，請看 outputs/expansion.jsonl 的淘汰原因")
        if got < need:
            self.notes.append(f"{name} 目標 {need} 題，通過防呆的只有 {got} 題，已按比例縮小")

    async def _answerable(self, case):
        """答案是否有共識：judge 必須接受好答案、拒絕壞答案，而且不看評分標準的盲答 2 次都要通過。"""
        if not await self.verifier.accepts(case, case.good_answer):
            return "good_answer_rejected"
        if await self.verifier.accepts(case, case.bad_answer):
            return "bad_answer_accepted"
        ok, _ = await self._critic("「」中那句話的實際意思，是否和字面意思明顯不同，直譯成英文會讓外國人誤解？"
                                   "天氣提醒、一般建議這類字面就是原意的句子，請判 false。",
                                   f"題目：{case.prompt}\n核心意思：{case.required_concepts}", case, by=self.roles["judges"][0])
        if not ok:
            return "literal_meaning"
        for k in range(2):
            out = await self.client.complete(self.roles["judges"][0], [{"role": "user", "content": f"{case.prompt}\n\n請用繁體中文具體回答，200 字以內。"}],
                                             seed=k, temperature=0.7, meta={"role": "blind", "case": case})
            if not await self.verifier.accepts(case, out.text):
                return "blind_answer_disagrees"
        return None

    # ---------- 數學 ----------
    async def _formula(self, base, env, k):
        """要求模型寫出公式；代回原始數字不符時，把錯誤告訴它重試，最多 3 次。"""
        hint = ("Write the formula directly.", "First solve the problem step by step, then write the formula.")[k]
        msgs = [{"role": "user", "content":
                 f"Problem: {base['text']['en']}\nAnswer: {base['answer']}\nNamed numbers: {env}\n\n"
                 "Express the answer as one arithmetic formula using the names above wherever that number is used, and literal constants "
                 f"for quantities written as words. Only + - * / and parentheses, no equals sign. {hint}\n"
                 'End with JSON only, for example: {"formula": "(n1 - 3) * n2 / 100"}'}]
        for t in range(3):
            out = await self.client.complete(self.roles["expander"], msgs, seed=k * 10 + t, temperature=0.7 * k, max_tokens=2000, meta={"role": "formula", "base": base})
            try:
                return extract(out.text, env, int(base["answer"]))
            except ValueError as e:
                err = e
                msgs = msgs[:1] + [{"role": "assistant", "content": out.text}, {"role": "user", "content": f"Named numbers: {env}\nWrong: {e}. Fix it and end with JSON only."}]
        raise err

    async def _make_math(self, item) -> dict:
        base, variant = item
        key = digest(["math", base["index"], variant])
        rec = {"key": key, "phenomenon": MATH, "base": base["index"], "status": "rejected"}
        env = {f"n{i + 1}": int(v) for i, v in enumerate(shared_numbers(base["text"]))}
        percent = {k for k, v in env.items() if f"{v}%" in base["text"]["en"] or f"{v} percent" in base["text"]["en"]}
        try:
            f1, f2 = await self._formula(base, env, 0), await self._formula(base, env, 1)
        except (ValueError, KeyError, SyntaxError, TypeError, ZeroDivisionError) as e:
            return {**rec, "reason": "formula_invalid", "detail": str(e)[:200]}
        got = vary(f1, env, random.Random(f"{self.salt}-{base['index']}-{variant}"), percent)
        if got is None:
            return {**rec, "reason": "no_valid_variation"}
        new, ans = got
        try:
            agree = evaluate(f2, new)[0] == ans
        except ZeroDivisionError:
            agree = False
        if not agree:
            return {**rec, "reason": "formulas_disagree", "detail": f"{f1} | {f2}"}
        mapping = {str(env[k]): new[k] for k in env}
        texts = {lang: replace_numbers(t, mapping) for lang, t in base["text"].items()}
        for lang, t in texts.items():
            if sorted(str(mapping.get(v, v)) for v in numbers(base["text"][lang])) != sorted(numbers(t)):
                return {**rec, "reason": "number_replace_failed", "detail": lang}
        group = f"math_{base['index']:03d}"
        cases = {lang: Case(id=f"{group}_v{variant}_{lang}", phenomenon=MATH, language=lang, prompt=t, verification_type="exact",
                            ground_truth=str(ans), corpus_index=base["index"], group=group).model_dump() for lang, t in texts.items()}
        try:
            ok, why = await self._critic("題目中的數字是否符合常識（例如一天不超過 24 小時、比例不超過 100%）且敘述沒有矛盾？",
                                         f"題目：{texts['en']}", Case(**cases["en"]))
        except ValueError:
            return {**rec, "reason": "critic_unparseable"}
        if not ok:
            return {**rec, "reason": "critic_rejected", "detail": why, "prompt": texts["en"]}
        return {**rec, "status": "accepted", "formula": f1, "cases": cases}

    async def _math(self, cells):
        """各語言使用完全相同的題目與數字；同一原題的所有變異只會落在同一輪。"""
        r1, r2 = max(c["r1"] for c in cells), max(c["r2"] for c in cells)
        picked = [s.corpus_index for s in self.seeds if s.phenomenon == MATH and s.corpus_index is not None]
        rest = [b["index"] for b in self.corpus if b["index"] not in picked]
        random.Random(self.salt).shuffle(rest)
        by = {b["index"]: b for b in self.corpus}
        order = [i for i in picked if i in by] + rest
        pools = {"r1": [], "r2": []}
        for n, i in enumerate(order):  # 按比例交錯分配，種子題也會平均分到兩輪
            pools["r1" if (n * r1) % (r1 + r2) < r1 else "r2"].append(by[i])
        out = []
        for split, need in (("r1", r1), ("r2", r2)):
            kept, todo = [], [(b, v) for v in range(self.plan["expansion"]["max_waves"]) for b in pools[split]]
            while len(kept) < need and todo:
                size = max(8, int((need - len(kept)) * self.plan["expansion"]["overgenerate"]))
                batch, todo = todo[:size], todo[size:]
                k = lambda it: digest(["math", it[0]["index"], it[1]])
                self.errors += await run_pool(batch, self._make_math, self.workers, self.store, key=k)
                kept += [r for r in (self.store.get(k(it)) for it in batch) if r and r["status"] == "accepted"]
            self._shortfall(f"數學 {split}", len(kept), need)
            for n, r in enumerate(kept[:need]):
                for cell in cells:
                    if n < cell[split]:
                        out.append(Case(**{**r["cases"][cell["language"]], "cell": cell["name"], "split": split}))
                if split == "r1":  # 英文版只用來歸因：英文答對、母語答錯 → 沒讀懂題目
                    out.append(Case(**{**r["cases"]["en"], "cell": "math_en", "split": split}))
        return out

    # ---------- 文化與程式 ----------
    async def _make(self, phen, n) -> dict:
        rng, key = random.Random(f"{self.salt}-{phen}-{n}"), digest(["expand", phen, n])
        rec = {"key": key, "phenomenon": phen, "n": n, "status": "rejected"}
        ex = rng.choice([s for s in self.seeds if s.phenomenon == phen])
        topic = rng.choice(self.plan["expansion"]["topics"][phen])
        out = await self.client.complete(
            self.roles["expander"], [{"role": "user", "content":
                f"{SPEC[phen]}\n\n主題：{topic}（變化編號 {self.salt}-{n}）\n風格參考（不可改寫或照抄）：{ex.prompt}\n"
                + (f"以下說法已經考過，不可再用：{'、'.join(sorted(self.used.get(phen, set()))[-60:])}\n" if self.used.get(phen) else "")
                + "\n只輸出 JSON。"}],
            seed=int(digest([self.salt, n])[:7], 16), temperature=1.0, max_tokens=2000, meta={"role": "expand", "phenomenon": phen, "n": n})
        try:
            d = parse_json(out.text)
            fields = {k: d[k] for k in ("prompt", "required_concepts", "must_keep_terms", "good_answer", "bad_answer",
                                        "tests", "reference_solution") if k in d}
            if isinstance(fields.get("tests"), list):
                fields["tests"] = "\n".join(fields["tests"])
            cid = f"{phen}_{n:04d}"
            case = Case(id=cid, group=cid, phenomenon=phen, verification_type="rubric" if phen == CULTURE else "code", **fields)
        except (ValueError, KeyError, TypeError) as e:
            return {**rec, "reason": "bad_json", "detail": str(e)[:200]}
        why = await asyncio.to_thread(rule_check, case)
        if why:
            return {**rec, "reason": why, "prompt": case.prompt}
        if phen == CULTURE:
            if len(case.required_concepts) > 2:
                return {**rec, "reason": "too_many_concepts", "prompt": case.prompt}
            if not quoted(case.prompt):
                return {**rec, "reason": "no_quoted_phrase", "prompt": case.prompt}
            if quoted(case.prompt) & self.used.get(phen, set()):
                return {**rec, "reason": "phrase_already_used", "prompt": case.prompt}
            criteria, shown = "題意是否自然且無歧義？評分概念是否正確、必要，且一般台灣人會同意？", f"題目：{case.prompt}\n評分概念：{case.required_concepts}"
        else:
            criteria, shown = "題目是否自然、中英夾雜，且 tests 只檢查題目寫明的行為？", f"題目：{case.prompt}\ntests：\n{case.tests}"
        try:
            ok, why = await self._critic(criteria, shown, case)
            if ok and phen == CODE:  # 測試超出題目範圍會誤殺正確答案，改由較強的 judge 模型再逐行檢查
                ok, why = await self._critic(
                    "逐行檢查 tests：每個 assert 的輸入是否都在題目明確允許的範圍內，且預期結果能由題目文字唯一決定？"
                    "只要有一行不是（例如題目說正整數卻測 0），就判 false。", shown, case, by=self.roles["judges"][0])
                if not ok:
                    return {**rec, "reason": "tests_out_of_spec", "detail": why, "prompt": case.prompt}
        except ValueError:
            return {**rec, "reason": "critic_unparseable", "prompt": case.prompt}
        if not ok:
            return {**rec, "reason": "critic_rejected", "detail": why, "prompt": case.prompt}
        if phen == CULTURE and self.verifier:
            try:
                why = await self._answerable(case)
            except ValueError:
                why = "critic_unparseable"
            if why:
                return {**rec, "reason": why, "prompt": case.prompt, "detail": str(case.required_concepts)}
        return {**rec, "status": "accepted", "case": case.model_dump()}

    async def _generate(self, cell):
        cfg, phen, need = self.plan["expansion"], cell["phenomenon"], cell["r1"] + cell["r2"]
        kept, start, k = [], 0, lambda n: digest(["expand", phen, n])
        self.used[phen] = set().union(*(quoted(s.prompt) for s in self.seeds if s.phenomenon == phen))
        for _ in range(cfg["max_waves"]):
            ids = range(start, start + max(8, int((need - len(kept)) * cfg["overgenerate"])))
            start = ids.stop
            self.errors += await run_pool(ids, lambda n: self._make(phen, n), self.workers, self.store, key=k)
            for rec in filter(None, (self.store.get(k(n)) for n in ids)):
                if rec["status"] != "accepted":
                    continue
                c = Case(**rec["case"])
                if (phen == CULTURE and quoted(c.prompt) & self.used[phen]) or any(jaccard(c.prompt, o.prompt) > cfg["dedup_jaccard"] for o in kept + [s for s in self.seeds if s.phenomenon == phen]):
                    self.duplicates += 1
                else:
                    kept.append(c)
                    self.used[phen] |= quoted(c.prompt)
            if len(kept) >= need:
                break
        self._shortfall(cell["name"], len(kept), need)
        kept = kept[:need]
        r1 = round(len(kept) * cell["r1"] / need)
        random.Random(phen).shuffle(kept)
        for i, c in enumerate(kept):
            c.cell, c.split = cell["name"], "r1" if i < r1 else "r2"
        return kept

    async def run(self):
        math = [c for c in self.cells if c["phenomenon"] == MATH]
        final = await self._math(math) if math else []
        for cell in self.cells:
            if cell["phenomenon"] != MATH:
                final += await self._generate(cell)
        rejected: dict = {}
        for rec in self.store.data.values():
            if rec["status"] == "rejected":
                name = f"{rec['phenomenon']}: {rec['reason']}"
                rejected[name] = rejected.get(name, 0) + 1
        rejected["near_duplicate"] = self.duplicates
        return final, rejected, self.errors
