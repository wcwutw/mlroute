import asyncio
import json
import random
import subprocess
import time
from collections import Counter
from pathlib import Path
from . import report
from .contracts import VERIFIER_VERSION, Case, Job, Prediction, digest
from .expand import MATH, Expander
from .rebalance import judge_hypothesis, paired_ci, rebalance
from .scheduler import run_pool
from .store import Store
from .strategies import run_job
from .verify import Verifier

BASE, CTRL, TRANS, CLF = "baseline", "resample_control", "always_translate", "classifier_route"


def dump(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def mean(xs):
    xs = list(xs)
    return sum(xs) / max(1, len(xs))


def lock_inputs(paths, run_dir: Path, tag=""):
    """記錄人工輸入的 hash；同一個 run 中途改動輸入會直接拒絕執行。"""
    h = digest([tag] + [Path(p).read_text(encoding="utf-8") for p in paths])
    f = run_dir / "lock.json"
    if f.exists():
        old = load(f)
        if old["hash"] != h:
            raise SystemExit("輸入檔在啟動後被修改。請還原，或用新的 --run-dir 重跑。")
        return old, True
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        commit = ""
    lock = {"hash": h, "tag": tag, "commit": commit or "n/a", "files": [str(p) for p in paths], "started": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    dump(f, lock)
    return lock, False


class Pipeline:
    def __init__(self, client, cfg, plan, seeds, corpus, classifier, run_dir, workers, mock=False, pilot=False):
        self.client, self.cfg, self.plan, self.seeds, self.corpus = client, cfg, plan, seeds, corpus
        self.classifier, self.dir, self.workers, self.mock, self.pilot = classifier, Path(run_dir), workers, mock, pilot
        self.preds = Store(self.dir / "outputs/predictions.jsonl")
        self.verdicts = Store(self.dir / f"outputs/verdicts_{VERIFIER_VERSION}.jsonl")
        self.verifier = Verifier(client, cfg["roles"]["judges"], plan["verification"]["min_judge_accuracy"])
        self.errors = []

    def job(self, case, model, strategy):
        return Job(case_id=case.id, case_hash=digest(case.model_dump(exclude={"split", "cell"})), model=model, strategy=strategy)

    async def by_model(self, items, fn, model_of, store=None, key=lambda k: k):
        """每個模型各有自己的 worker pool。共用一個 pool 時，慢的模型會占住所有 worker，讓快的模型閒置。"""
        groups = {}
        for it in items:
            groups.setdefault(model_of(it), []).append(it)
        out = await asyncio.gather(*(run_pool(v, fn, self.cfg["models"][m].get("concurrency", 8), store, key=key)
                                     for m, v in groups.items()), return_exceptions=True)
        for r in out:
            if isinstance(r, BaseException):
                raise r
        return [e for r in out for e in r]

    async def execute(self, triples):
        """triples: [(case, model, strategy)]。推理與驗收各自可續傳。"""
        triples = list(triples)
        routed = [t for t in triples if t[2] == CLF]
        direct = [t for t in triples if t[2] != CLF] + [(c, m, s) for c, m, _ in routed for s in (BASE, TRANS)]
        jobs = {self.job(*t).key: (self.job(*t), t[0]) for t in direct}
        infer = lambda k: run_job(self.client, *jobs[k])
        check = lambda k: self.verifier.verify(jobs[k][1], Prediction(**self.preds.get(k)))
        for fn, store in ((infer, self.preds), (check, self.verdicts)):
            for _ in range(2):  # 整批跑完後自動補跑一次失敗的 job
                if fn is infer:
                    errs = await self.by_model(jobs, fn, lambda k: jobs[k][0].model, store)
                else:
                    errs = await run_pool([k for k in jobs if k in self.preds], fn, self.workers, store, key=lambda k: k)
                if not errs:
                    break
            self.errors += errs
        await self.route(routed)

    async def route(self, triples, batch=64):
        """論文 classifier：從已生成的母語與翻譯回答中選一個。不重新推理，也不重新批改。"""
        todo = []
        for c, m, _ in triples:
            k = self.job(c, m, CLF).key
            (bp, bv), (tp, tv) = self.look(c, m, BASE), self.look(c, m, TRANS)
            if bv and tv and not (k in self.preds and k in self.verdicts):
                todo.append((k, c, m, bp, bv, tp, tv))
        for i in range(0, len(todo), batch):
            part = todo[i:i + batch]
            items = [{"model": m, "language": c.language.split("-")[0], "phenomenon": c.phenomenon, "question": c.prompt,
                      "native_response": bp["answer"], "translated_question": tp["extra"]["translated_question"],
                      "translated_response": tp["extra"]["translated_response"]} for _, c, m, bp, _, tp, _ in part]
            picks = await asyncio.to_thread(self.classifier.decide_batch, items)
            if len(picks) != len(items) or not set(picks) <= {"native", "translate"}:
                raise RuntimeError('decide_batch 必須回傳與輸入等長的 "native" / "translate" 清單')
            for (k, c, m, bp, bv, tp, tv), pick in zip(part, picks):
                p, v = (tp, tv) if pick == "translate" else (bp, bv)
                total = {x: bp[x] + tp[x] for x in ("calls", "tokens_in", "tokens_out", "latency_s")}  # 兩種回答都要先生成
                self.preds.put(Prediction(key=k, job=self.job(c, m, CLF), answer=p["answer"], truncated=p["truncated"],
                                          extra={"choice": pick}, **total).model_dump())
                self.verdicts.put({**v, "key": k})

    def look(self, case, model, strategy):
        k = self.job(case, model, strategy).key
        return self.preds.get(k), self.verdicts.get(k)

    def card(self, cases, model, cell, strat, split):
        rows = []
        for c in cases:
            if c.cell == cell and c.split == split:
                b, t, s = (self.look(c, model, x) for x in (BASE, CTRL, strat))
                if b[1] and t[1] and s[1]:
                    rows.append((c, b, t, s))
        if not rows:
            raise RuntimeError(f"{model}/{cell}/{strat} 沒有可用結果，前幾個錯誤：{self.errors[:3]}")
        base, ctrl, treat = ({r[0].id: r[i][1]["passed"] for r in rows} for i in (1, 2, 3))
        groups = {r[0].id: r[0].group for r in rows}
        bad = [r[3] for r in rows if not r[3][1]["passed"]]
        card = {
            "branch": f"{model}/{cell}/{strat}", "model": model, "cell": cell, "strategy": strat, "split": split, "n": len(rows),
            "baseline": mean(base.values()), "control": mean(ctrl.values()), "accuracy": mean(treat.values()),
            "vs_control": paired_ci(treat, ctrl, groups), "vs_baseline": paired_ci(treat, base, groups),
            "fix_rate": mean(treat[i] for i in base if not base[i]), "luck_rate": mean(ctrl[i] for i in base if not base[i]), "break_rate": mean(not treat[i] for i in base if base[i]),
            "lang_ok": mean(r[3][1]["lang_ok"] for r in rows), "mean_confidence": mean(r[3][1]["confidence"] for r in rows),
            "avg_calls": mean(r[3][0]["calls"] for r in rows), "avg_latency_s": mean(r[3][0]["latency_s"] for r in rows),
            "avg_tokens": mean(r[3][0]["tokens_in"] + r[3][0]["tokens_out"] for r in rows),
            "failure_types": Counter(v["failure_type"] for _, v in bad), "failed_prediction_keys": [p["key"] for p, _ in bad][:10],
        }
        dump(self.dir / "evidence" / f"branch_{model}_{cell}_{strat}_{split}.json", card)
        return card

    async def bench(self, cases):
        """兩組不重疊的題目分別以 1 與 N workers 執行，避免 prefix cache 灌水。"""
        f = self.dir / "outputs/bench_v2.json"
        if f.exists():
            return load(f)
        pool = sorted(cases, key=lambda c: (c.cell, c.id))
        a, b = pool[0::2], pool[1::2]
        models = self.plan["round_1_breadth_scan"]["models"]
        n = min(self.plan["benchmark_jobs"] // len(models), len(b))
        pick = lambda xs: [(xs[i * len(xs) // n], m) for i in range(n) for m in models]
        times, tokens = [], []
        total = sum(self.cfg["models"][m].get("concurrency", 8) for m in models)
        for group, w in ((pick(a), 1), (pick(b), total)):
            done = []

            async def one(item):
                c, m = item
                rec = await run_job(self.client, self.job(c, m, BASE), c)
                done.append(rec["tokens_out"])
                return rec
            t = time.perf_counter()
            ident = lambda x: (x[0].id, x[1])
            errs = await (run_pool(group, one, 1, key=ident) if w == 1 else self.by_model(group, one, lambda x: x[1], key=ident))
            tokens.append(sum(done))
            times.append(time.perf_counter() - t)
            if errs:
                self.errors += errs
                return None
        # 兩組題目的回答長度不同，所以用每秒輸出 token 數比較，而不是直接比時間
        rate = [k / t for k, t in zip(tokens, times)]
        res = {"n": n * len(models), "workers": total, "serial_s": times[0], "parallel_s": times[1],
               "serial_tps": rate[0], "parallel_tps": rate[1], "speedup": rate[1] / rate[0]}
        dump(f, res)
        return res

    # ---------- 分析 ----------
    def routing(self, cases, models, cells, with_clf):
        rows = []
        for m in models:
            for cell in cells:
                r = []
                for c in cases:
                    if c.cell == cell and c.split == "r1":
                        b, t, k = (self.look(c, m, s) for s in (BASE, TRANS, CLF))
                        if b[1] and t[1] and (k[1] or not with_clf):
                            r.append((b[1]["passed"], t[1]["passed"], with_clf and k[1]["passed"], with_clf and k[0]["extra"]["choice"] == "translate"))
                if r:
                    rows.append({"name": f"{m} / {cell}", "n": len(r), "native": mean(x[0] for x in r), "translate": mean(x[1] for x in r),
                                 "classifier": mean(x[2] for x in r), "oracle": mean(x[0] or x[1] for x in r), "rate": mean(x[3] for x in r)})
        return rows

    def attribution(self, cases, models):
        en = {c.id.rsplit("_", 1)[0]: c for c in cases if c.cell == "math_en"}
        rows = []
        for m in models:
            for cell in [x["name"] for x in self.plan["round_1_breadth_scan"]["cells"] if x["phenomenon"] == MATH]:
                pairs = []
                for c in cases:
                    ref = en.get(c.id.rsplit("_", 1)[0])
                    if c.cell == cell and c.split == "r1" and ref:
                        v, e = self.look(c, m, BASE)[1], self.look(ref, m, BASE)[1]
                        if v and e:
                            pairs.append((v["passed"], e["passed"]))
                wrong = [e for v, e in pairs if not v]
                rows.append([m, cell, report.pct(mean(e for _, e in pairs)), len(wrong), sum(wrong), len(wrong) - sum(wrong)])
        return rows

    def floor_examples(self, cases, floors, seed, n=2):
        """接近全錯的組合：隨機抽幾題，附上英文原題與模型自己的翻譯，方便看出錯在哪裡。"""
        en = {c.id.rsplit("_", 1)[0]: c for c in cases if c.cell == "math_en"}
        out = []
        for m, cell in floors:
            pool = []
            for c in cases:
                if c.cell == cell and c.split == "r1":
                    (bp, bv), (tp, tv) = self.look(c, m, BASE), self.look(c, m, TRANS)
                    if bv and tv and not bv["passed"] and not tv["passed"]:
                        ref = en.get(c.id.rsplit("_", 1)[0])
                        pool.append({"model": m, "cell": cell, "case_id": c.id, "prompt": c.prompt, "english": ref.prompt if ref else None,
                                     "gold": c.ground_truth or "；".join(c.required_concepts) or c.tests, "native": bp["answer"],
                                     "model_translation": tp["extra"].get("translated_question"), "translated": tp["answer"]})
            out += random.Random(f"{seed}{m}{cell}").sample(pool, min(n, len(pool)))
        return out

    def usage(self):
        """用量跨續傳累加。"""
        f = self.dir / "outputs/usage.json"
        total = load(f) if f.exists() else {}
        for m, u in self.client.usage.items():
            acc = total.setdefault(m, {})
            for k, v in u.items():
                acc[k] = acc.get(k, 0) + v
        dump(f, total)
        rows = []
        for m, u in total.items():
            c, usd = self.cfg["models"][m], "n/a"
            if c.get("usd_per_1m_in") is not None and c.get("usd_per_1m_out") is not None:
                usd = f"{(u.get('tokens_in', 0) * c['usd_per_1m_in'] + u.get('tokens_out', 0) * c['usd_per_1m_out']) / 1e6:.2f}"
            rows.append([m, u.get("calls", 0), u.get("retries", 0), u.get("tokens_in", 0), u.get("tokens_out", 0), usd])
        return rows

    # ---------- 主流程 ----------
    async def run(self, lock, resumed):
        t0, log = time.perf_counter(), lambda m: print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
        try:
            await self._run(lock, resumed, t0, log)
        except BaseException:
            self.usage()  # 中斷時仍保留已花費的用量
            raise

    async def _run(self, lock, resumed, t0, log):
        r1cfg = self.plan["round_1_breadth_scan"]
        models, strats = r1cfg["models"], r1cfg["repair_strategies"]
        cells = [c["name"] for c in r1cfg["cells"]]
        if CLF in strats:
            log("載入 classifier")
            await asyncio.to_thread(self.classifier.load)

        log("校準 judge")
        f = self.dir / f"outputs/calibration_{VERIFIER_VERSION}.json"
        if f.exists():
            calib = self.verifier.load_calibration(load(f))
        else:
            calib = await self.verifier.calibrate(self.seeds)
            dump(f, calib)

        log("擴增與防呆")
        f, g = self.dir / "outputs/expanded_cases.json", self.dir / "outputs/rejected_summary.json"
        if f.exists() and g.exists():  # 題目集一旦定案就固定，續傳不會改變
            cases, saved = [Case(**c) for c in load(f)], load(g)
            rejected, notes = saved["counts"], saved["notes"]
        else:
            exp = Expander(self.client, self.cfg["roles"], self.plan, self.seeds, self.corpus, Store(self.dir / "outputs/expansion.jsonl"), self.workers, self.verifier)
            cases, rejected, errs = await exp.run()
            self.errors += errs
            notes = exp.notes
            dump(f, [c.model_dump() for c in cases])
            dump(g, {"counts": rejected, "notes": notes})
        n_scored = sum(c.cell != "math_en" for c in cases)
        log(f"通過 {n_scored} 題（另有 {len(cases) - n_scored} 題英文對照）；淘汰 {sum(rejected.values())} 題")

        log("量測加速比")
        bench = await self.bench(cases)

        log("Baseline：全部題目 × 全部模型")
        await self.execute([(c, m, BASE) for c in cases for m in models])
        log("Round 1：廣度掃描")
        await self.execute([(c, m, s) for c in cases if c.split == "r1" and c.cell != "math_en" for m in models for s in [CTRL, *strats]])
        r1 = [self.card(cases, m, p, s, "r1") for m in models for p in cells for s in strats]

        warnings, floors = list(notes), []
        for m in models:
            for p in cells:
                group = [c for c in r1 if c["model"] == m and c["cell"] == p]
                accs = [group[0]["baseline"]] + [c["accuracy"] for c in group]
                if max(accs) <= 0.1 or min(accs) >= 0.95:
                    warnings.append(f"{m}/{p}：所有策略都接近{'全錯' if max(accs) <= 0.1 else '全對'}，這個組合無法比較策略")
                if max(accs) <= 0.1:
                    floors.append((m, p))
        for w in warnings:
            log("警告：" + w)

        decision = rebalance(r1, self.plan["rebalance_policy"])
        dump(self.dir / "outputs/rebalance_log.json", decision)
        action = {d["branch"]: d["action"] for d in decision["decisions"]}
        for c in r1:
            c["action"] = action[c["branch"]]
        promoted = decision["promoted"]
        log("Round 2：" + (", ".join(p["branch"] for p in promoted) or "無晉級分支"))
        await self.execute([(c, p["model"], s) for p in promoted for c in cases if c.split == "r2" and c.cell == p["cell"] for s in (CTRL, p["strategy"])])
        r2 = []
        for p in promoted:
            card = self.card(cases, p["model"], p["cell"], p["strategy"], "r2")
            card["r1_gain"] = next(c["vs_baseline"] for c in r1 if c["branch"] == card["branch"])
            r2.append(card)

        hyps = []
        for h in self.plan["hypotheses"]:
            for m in models:
                name = f"{m}/{h['cell']}/{h['strategy']}"
                card = next((c for c in r2 + r1 if c["branch"] == name), None)  # 有 Round 2 就以 Round 2 為準
                if card:
                    accs = [card["baseline"], card["accuracy"]]
                    flat = "接近全對" if min(accs) >= 0.95 else "接近全錯" if max(accs) <= 0.1 else None  # 沒有進步或退步的空間
                    hyps.append({**h, "model": m, "split": card["split"], "ci": card["vs_baseline"],
                                 "verdict": f"無法判定（{flat}）" if flat else judge_hypothesis(h["direction"], card["vs_baseline"], h.get("margin", 0.1))})
        dump(self.dir / "outputs/hypotheses.json", hyps)

        fails = Counter()
        for c in cases:
            for m in models:
                v = self.look(c, m, BASE)[1]
                if v and not v["passed"] and c.cell != "math_en":
                    fails[(m, c.cell, v["failure_type"])] += 1
        samples = []
        for card in r2 + r1:
            for c in cases:
                if c.cell == card["cell"] and c.split == card["split"]:
                    b, a = self.look(c, card["model"], BASE), self.look(c, card["model"], card["strategy"])
                    if b[1] and a[1] and not (b[1]["passed"] and a[1]["passed"]):
                        samples.append({"case_id": c.id, "branch": card["branch"], "cell": card["cell"], "prompt": c.prompt,
                                        "gold": c.ground_truth or "；".join(c.required_concepts) or c.tests,
                                        "before": b[0]["answer"], "after": a[0]["answer"], "before_ok": b[1]["passed"], "after_ok": a[1]["passed"],
                                        "before_type": b[1]["failure_type"], "after_type": a[1]["failure_type"]})
        dump(self.dir / "outputs/before_after.json", samples)
        dump(self.dir / "outputs/errors.json", self.errors)

        dump(self.dir / "outputs/floor_examples.json", floor := self.floor_examples(cases, floors, lock["hash"]))
        md = report.build(dict(floor=floor, mock=self.mock, pilot=self.pilot, lock=lock, n_cases=n_scored, n_seeds=len(self.seeds), n_errors=len(self.errors),
                               warnings=warnings, hypotheses=hyps, r1=r1, r2=r2, routing=self.routing(cases, models, cells, CLF in strats) if TRANS in strats or CLF in strats else [], with_clf=CLF in strats,
                               rebalance=decision, failures=[[*k, v] for k, v in fails.most_common()], attribution=self.attribution(cases, models),
                               calibration=calib, rejected=rejected, elapsed_s=time.perf_counter() - t0, resumed=resumed,
                               workers=self.workers, bench=bench,
                               parallel="、".join(f"{m} {self.cfg['models'][m].get('concurrency', 8)}" for m in models), usage=self.usage(), samples=samples))
        (self.dir / "REPORT.md").write_text(md, encoding="utf-8")
        if not (self.mock or self.pilot):
            Path("REPORT.md").write_text(md, encoding="utf-8")  # 正式執行另存一份在 repo 根目錄
        log(f"完成：{self.dir / 'REPORT.md'}（基礎設施錯誤 {len(self.errors)} 筆）")
