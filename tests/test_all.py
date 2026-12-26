import asyncio
import json
import random
import subprocess
import sys
import httpx
import pytest
from mlroute.contracts import Case, Job, Prediction
from mlroute.expand import rule_check
from mlroute.formula import evaluate, vary
from mlroute.llm import BaseClient, BudgetExceeded, Completion, HTTPClient, MockLLM, Retryable
from mlroute.rebalance import judge_hypothesis, paired_ci, rebalance
from mlroute.scheduler import run_pool
from mlroute.store import Store
from mlroute.strategies import STRATEGIES, run_job
from mlroute.textutil import final_number, is_traditional_chinese, language_ok, numbers, replace_numbers, shared_numbers
from mlroute.verify import Verifier, exec_code

POLICY = json.load(open("plan.json"))["rebalance_policy"]


def test_retry_no_loss_no_duplicates_and_resume(tmp_path):
    cl = MockLLM({"m": {"concurrency": 8}}, latency=0, p_429=.1, p_timeout=.2)
    ran = []

    async def fn(i):
        await cl.complete("m", [{"role": "user", "content": str(i)}])
        ran.append(i)
        return {"key": str(i)}
    st = Store(tmp_path / "a.jsonl")
    assert asyncio.run(run_pool([*range(100), *range(100)], fn, 16, st, key=str)) == []
    assert sorted(ran) == list(range(100)) and cl.usage["m"]["retries"] > 0
    with (tmp_path / "a.jsonl").open("a") as f:
        f.write('{"key": "bro')  # 模擬寫到一半中斷
    st2 = Store(tmp_path / "a.jsonl")
    st2.put({"key": "new"})
    assert len(Store(tmp_path / "a.jsonl").data) == 101
    asyncio.run(run_pool(range(100), fn, 16, st2, key=str))
    assert len(ran) == 100


def test_one_failure_does_not_stop_batch():
    async def fn(i):
        if i == 3:
            raise ValueError("x")
        return {"key": i}
    assert [e[0] for e in asyncio.run(run_pool(range(10), fn, 4, key=lambda i: i))] == [3]


def test_call_cap_stops_run():
    cl = MockLLM({"m": {"max_calls": 5}}, latency=0, p_429=0, p_timeout=0)

    async def fn(i):
        await cl.complete("m", [])
        return {"key": i}
    with pytest.raises(BudgetExceeded):
        asyncio.run(run_pool(range(20), fn, 4, key=lambda i: i))
    assert cl.usage["m"]["attempts"] == 5


def test_http_client_retries_429_then_parses():
    hits, bodies = [], []

    def handler(req):
        hits.append(1)
        bodies.append(json.loads(req.content))
        if len(hits) == 1:
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"content": "好"}, "finish_reason": "stop"}],
                                         "usage": {"prompt_tokens": 3, "completion_tokens": 1}})

    async def go():
        cl = HTTPClient({"m": {"base_url": "http://x/v1", "model_id": "id", "send_sampling": False,
                               "max_tokens_param": "max_completion_tokens"}}, backoff=0.001)
        await cl.http.aclose()
        cl.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        out = await cl.complete("m", [{"role": "user", "content": "hi"}])
        await cl.close()
        return out
    assert asyncio.run(go()) == Completion("好", 3, 1, False)
    assert len(hits) == 2 and "temperature" not in bodies[0] and "max_completion_tokens" in bodies[0]


@pytest.mark.parametrize("t,ok", [
    ("台灣的主管說先放著，後來就只是擱置了，里長也這麼說。", True), ("这个函数会处理数据，说明如下。", False),
    ("Here is the answer you wanted.", False), ("這個 function 會把 list 轉成 tensor。", True), ("", False),
    ("皇后在茶几旁吃麵，干涉他的念頭。范先生姓游，準備了週年慶。", True)])
def test_language(t, ok):
    assert is_traditional_chinese(t) is ok


@pytest.mark.parametrize("t,n", [("先算 3+4\n答案：1,234", "1234"), ("**答案：48**", "48"), ("答案：-5 歲", "-5"),
                                 ("答案是 7。共 2 步", "7"), ("所以得到 12", "12"), ("不知道", None), ("答案：$48$", "48"), ("答案：\\boxed{48}", "48"), ("উত্তর: ৪৮", "48"), ("Ìdáhùn: 1,250", "1250"), ("ধাপ ১\nউত্তর: ১,২৫০ টাকা", "1250"), ("Hatua 2\nJibu: 48", "48"), ("సమాధానం: 48", "48"), ("คำตอบ: ๔๘ บาท", "48"), ("정답: 1,250원", "1250"), ("답은 48개입니다. 총 2일", "48"), ("उत्तर: ₹४८", "48")])
def test_final_number(t, n):
    assert final_number(t) == n


def test_exec_code():
    assert exec_code("def f(x): return x+1", "assert f(1)==2")[0]
    assert not exec_code("def f(x): return x", "assert f(1)==2")[0]
    assert not exec_code("import sys; sys.exit(0)", "assert False")[0]  # 提早退出不能算通過
    assert not exec_code("while True: pass", "", timeout=2)[0]


def test_language_ok_other_languages():
    assert language_ok("মোট ৪৮টি আপেল আছে", "bn") and not language_ok("There are 48 apples in total", "bn")
    assert language_ok("Kwa hivyo jumla ya maapulo ni 48", "sw") and not language_ok("So the total is 48 apples", "sw")
    assert language_ok("รวมทั้งหมด 48 ลูก", "th") and not language_ok("48 apples", "te")
    assert language_ok("모두 48개입니다", "ko") and language_ok("कुल 48 सेब हैं", "hi") and not language_ok("48 apples", "ko")
    assert language_ok("Iye ápù tó kù jẹ́ mẹ́rin", "yo") and not language_ok("The number of apples is four", "yo")


def test_formula_is_safe_and_varies_sensibly():
    env = {"n1": 16, "n2": 2}
    assert evaluate("(n1 - 3 - 4) * n2", env)[0] == 18
    for bad in ("__import__('os')", "n1 ** 99", "n1.real", "[1][0]"):
        with pytest.raises((ValueError, KeyError)):
            evaluate(bad, env)
    rng = random.Random(0)
    for _ in range(100):
        new, ans = vary("(n1 - 3 - 4) * n2", env, rng)
        assert ans == (new["n1"] - 7) * new["n2"] > 0 and ans != 18
        new, ans = vary("n1 * n2 / 100", {"n1": 200, "n2": 60}, rng, percent={"n2"})
        assert new["n2"] <= 95 and ans * 100 == new["n1"] * new["n2"]


def test_numbers_replaced_in_parallel():
    texts = {"en": "Buy 80,000 at 5% with 3 and 3 more, 7.", "bn": "৮০,০০০ ও ৫% এবং ৩, ৩, ৭।"}
    assert shared_numbers(texts) == ["80000", "5", "7"]
    out = {k: replace_numbers(v, {"80000": 70000, "5": 7, "7": 5}) for k, v in texts.items()}
    assert out["en"] == "Buy 70,000 at 7% with 3 and 3 more, 5." and numbers(out["bn"]) == ["70000", "7", "3", "3", "5"]


def test_critic_rules_reject_wrong_reference_and_vacuous_tests():
    kw = dict(id="x", phenomenon="code_switching_drift", verification_type="code", prompt="幫我寫 function `f` 把數字加一並解釋", must_keep_terms=["f"])
    assert rule_check(Case(**kw, reference_solution="def f(x): return x", tests="assert f(1)==2")) == "reference_fails_tests"
    assert rule_check(Case(**kw, reference_solution="def f(x): return x+1", tests="assert True")) == "tests_are_vacuous"


class Spy(BaseClient):
    def __init__(self, reply="好"):
        super().__init__({"m": {}, "j": {}}, backoff=0)
        self.seen, self.reply = [], reply

    async def _call(self, model, messages, *a):
        self.seen += [m["content"] for m in messages]
        return Completion(self.reply)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_no_gold_leaks_into_prompts(strategy):
    spy = Spy()
    c = Case(id="c", phenomenon="code_switching_drift", verification_type="code", prompt="寫一個 function", ground_truth="GOLD1", tests="GOLD2",
             reference_solution="GOLD3", group="GOLD9", required_concepts=["GOLD4"], good_answer="GOLD5", bad_answer="GOLD6", must_keep_terms=["GOLD7"], expected_failure_mode="GOLD8")
    asyncio.run(run_job(spy, Job(case_id="c", case_hash="h", model="m", strategy=strategy), c))
    assert spy.seen and "GOLD" not in "".join(spy.seen)


def test_uncalibrated_judge_stops_pipeline():
    c = Case(id="c", phenomenon="cultural_idiom_loss", verification_type="rubric", prompt="p", required_concepts=["a"], good_answer="g", bad_answer="b")
    with pytest.raises(RuntimeError, match="校準"):
        asyncio.run(Verifier(Spy('{"results": [true]}'), ["j"]).calibrate([c]))  # 永遠說好的 judge


def card(name, gain, lo, hi, calls=2, split="r1", cell=None):
    return dict(branch=name, model="m", cell=cell or name, strategy=name, split=split, vs_baseline=(gain, lo, hi, 40), avg_calls=calls)


def test_rebalance():
    out = rebalance([card("bad", -.2, -.3, -.1), card("noisy_zero", 0, -.1, .1), card("a", .3, .1, .5), card("b", .2, 0, .4), card("c", .1, -.1, .3)], POLICY)
    assert {d["branch"]: d["action"] for d in out["decisions"]} == {"bad": "prune", "noisy_zero": "prune", "a": "promote", "b": "promote", "c": "hold"}
    out = rebalance([card("a", .3, .1, .5, cell="z"), card("b", .2, 0, .4, cell="z"), card("c", .1, 0, .3)], POLICY)
    assert [d["action"] for d in out["decisions"]] == ["promote", "hold", "promote"]  # 同一組合只晉級一種策略
    with pytest.raises(AssertionError):
        rebalance([card("x", .3, .1, .5, split="r2")], POLICY)


def test_paired_ci():
    a = {i: True for i in range(40)}
    assert paired_ci(a, a)[:3] == [0, 0, 0]
    m, lo, hi, n = paired_ci(a, {i: i % 2 == 0 for i in range(40)})
    assert m == .5 and 0 < lo < .5 < hi and n == 40
    b = {i: i % 20 < 10 for i in range(40)}
    wide = paired_ci(a, b, {i: i // 10 for i in range(40)})  # 40 題其實只有 4 個原題，區間必須變寬
    assert wide[2] - wide[1] > hi - lo


def test_hypothesis_rules():
    assert judge_hypothesis("greater", [.2, .1, .3, 40]) == "成立" and judge_hypothesis("greater", [.1, -.1, .3, 40]) == "證據不足"
    assert judge_hypothesis("less", [.2, .1, .3, 40]) == "被推翻" and judge_hypothesis("no_difference", [0, -.05, .05, 40]) == "成立"


def test_end_to_end_mock_resume_and_lock(tmp_path):
    files = {n: tmp_path / n for n in ("plan.json",)}
    plan = json.load(open("plan.json"))
    plan["round_1_breadth_scan"]["repair_strategies"] = ["always_translate", "classifier_route", "glossary_anchor"]
    files["plan.json"].write_text(json.dumps(plan))
    cmd = [sys.executable, "run.py", "--mock", "--run-dir", str(tmp_path / "r"), "--plan", str(files["plan.json"])]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    rep = (tmp_path / "r/REPORT.md").read_text()
    cases = json.load(open(tmp_path / "r/outputs/expanded_cases.json"))
    math = [c for c in cases if c["cell"].startswith("math_")]
    r1, r2 = ({c["group"] for c in math if c["split"] == s} for s in ("r1", "r2"))
    assert r1 and r2 and not r1 & r2  # 同一原題不可跨輪
    truth = {lang: {c["id"].rsplit("_", 1)[0]: c["ground_truth"] for c in math if c["cell"] == f"math_{lang}"} for lang in ("yo", "bn", "sw", "hi")}
    assert truth["hi"] == truth["bn"] == truth["sw"] and truth["yo"].items() <= truth["bn"].items() and truth["yo"]
    assert "失敗案例：接近全錯的組合" in rep and "無法判定（接近全錯）" in rep
    assert "假設檢驗" in rep and "論文 classifier" in rep and "## 摘要" in rep
    assert "MOCK" in rep and len(json.load(open(tmp_path / "r/outputs/expanded_cases.json"))) >= 200
    size = (tmp_path / "r/outputs/predictions.jsonl").stat().st_size
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    assert (tmp_path / "r/outputs/predictions.jsonl").stat().st_size == size  # 續傳沒有重跑
    files["plan.json"].write_text(json.dumps(plan) + "\n")
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode != 0 and "被修改" in p.stderr


def test_failed_jobs_get_a_second_pass(tmp_path):
    from mlroute.pipeline import Pipeline
    cfg = json.load(open("models.json"))
    cl = MockLLM(cfg["models"], latency=0, p_429=0, p_timeout=0)
    cl.max_retries, real, n = 0, cl._call, []

    async def flaky(*a):
        n.append(1)
        if len(n) == 1:
            raise Retryable("x")
        return await real(*a)
    cl._call = flaky
    p = Pipeline(cl, cfg, json.load(open("plan.json")), [], [], None, tmp_path, 4, True)
    c = Case(id="c", phenomenon="non_en_multistep_reasoning", verification_type="exact", prompt="p", ground_truth="3")
    asyncio.run(p.execute([(c, "qwen", "baseline"), (c, "llama", "baseline")]))
    assert p.errors == [] and len(p.preds.data) == len(p.verdicts.data) == 2


def test_classifier_route_reuses_outputs_and_never_sees_gold(tmp_path):
    from mlroute.pipeline import Pipeline
    seen = []

    class Clf:
        def decide_batch(self, items):
            seen.extend(items)
            return ["translate"] * len(items)
    cfg = json.load(open("models.json"))
    cl = MockLLM(cfg["models"], latency=0, p_429=0, p_timeout=0)
    p = Pipeline(cl, cfg, json.load(open("plan.json")), [], [], Clf(), tmp_path, 4, True)
    c = Case(id="c", group="g", cell="math_yo", phenomenon="non_en_multistep_reasoning", language="yo", verification_type="exact", prompt="p", ground_truth="987654")
    asyncio.run(p.execute([(c, "qwen", "classifier_route")]))
    (rp, rv), (tp, tv) = p.look(c, "qwen", "classifier_route"), p.look(c, "qwen", "always_translate")
    assert rp["answer"] == tp["answer"] and rv["passed"] == tv["passed"] and rp["calls"] == 3
    assert cl.usage["qwen"]["calls"] == 3  # 沒有額外推理
    assert set(seen[0]) == {"model", "language", "phenomenon", "question", "native_response", "translated_question", "translated_response"}


def test_unfinished_inputs_are_blocked(tmp_path):
    (tmp_path / "mission.md").write_text("TODO")
    p = subprocess.run([sys.executable, "run.py", "--mission", str(tmp_path / "mission.md"), "--run-dir", str(tmp_path / "x")], capture_output=True, text=True)
    assert p.returncode != 0 and "啟動前檢查未通過" in p.stderr and "mission.md" in p.stderr and not (tmp_path / "x").exists()


def test_prepare_and_audit(tmp_path):
    sys.path.insert(0, "scripts")
    import prepare_math
    from mlroute.expand import usable
    assert [prepare_math.final_answer(r) for r in ({"answer": "2 + 2\n#### 70,000"}, {"answer": 18}, {"answer": None, "answer_number": 3}, {"answer": "४८"})] == ["70000", "18", "3", "48"]
    rows = {k: [("Has 12 and 30.", "42"), ("no digits", "5"), ("7 cats", "9"), ("8 dogs", "9")] for k in ("en", "zh", "bn", "yo", "sw")}
    rows["yo"][2], rows["sw"][3] = ("7 cats", "8"), ("dogs", "9")
    corpus, dropped = prepare_math.align(rows)
    assert [b["index"] for b in corpus] == [0, 1, 3] and sum(dropped.values()) == 1
    assert [b["index"] for b in usable(corpus, ["en", "yo"])] == [0, 3] and [b["index"] for b in usable(corpus, ["en", "sw"])] == [0]
    r = tmp_path / "r"
    run = lambda *a: subprocess.run([sys.executable, *a], capture_output=True, text=True)
    assert run("run.py", "--mock", "--pilot", "--run-dir", str(r)).returncode == 0
    assert run("scripts/audit.py", "sample", str(r)).returncode == 0
    f = r / "audit_sheet.csv"
    import csv
    rows = list(csv.DictReader(f.open(encoding="utf-8-sig", newline="")))
    assert "passed" not in rows[0]
    with f.open("w", encoding="utf-8-sig", newline="") as h:
        w = csv.DictWriter(h, rows[0].keys()); w.writeheader(); w.writerows({**x, "human": "1"} for x in rows)
    out = run("scripts/audit.py", "score", str(r))
    assert "合計一致" in out.stdout, out.stderr
    assert "修復前" in run("scripts/audit.py", "demo", str(r), "-n", "2").stdout


def test_pilot_over_real_http(tmp_path):
    """用本機假伺服器走一次真正的 HTTP 路徑（不是 MockLLM），涵蓋啟動前檢查、試跑與環境檢查。"""
    import re
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    lock, count = threading.Lock(), [0]

    def reply(p):
        with lock:
            count[0] += 1
            n = count[0]
        h = f"{random.Random(n).getrandbits(160):x}"
        if "Named numbers" in p:
            return 'So \\frac{1}{2} {n1}...\n{"formula": "x = n1 \\\\times n2 - n3"}'
        if "獨立審題員" in p:
            return '{"ok": true, "reason": ""}'
        if "逐項判斷" in p:
            good = "字面" not in p.split("<answer>")[1] and any(s["good_answer"] in p for s in seeds if s.get("good_answer")) or "GOOD" in p
            return json.dumps({"results": [good] * int(re.search(r"共 (\d+) 個", p).group(1))})
        if "直譯成英文會失去原意" in p:
            return json.dumps({"prompt": f"長輩說「{h[:12]}」，這句話是什麼意思？", "required_concepts": ["x"], "good_answer": "GOOD", "bad_answer": "b"}, ensure_ascii=False)
        if "中英夾雜的 Python 指令題" in p:
            return json.dumps({"prompt": f"{h} 請寫 function `f_{n}` 回傳 {n}", "reference_solution": f"def f_{n}():\n    return {n}",
                               "tests": [f"assert f_{n}() == {n}"], "must_keep_terms": [f"f_{n}"]}, ensure_ascii=False)
        m = re.search(r"`f_(\d+)`", p)
        return f"這是 f_{m[1]} 的說明。\n```python\ndef f_{m[1]}():\n    return {m[1]}\n```" if m else "GOOD 答案：7"

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = json.dumps({"choices": [{"message": {"content": reply(body["messages"][-1]["content"])}, "finish_reason": "stop"}],
                              "usage": {"prompt_tokens": 1, "completion_tokens": 1}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass
    base = json.load(open("examples/seed_mock.json"))
    corpus = json.load(open("examples/math_parallel_mock.json"))
    seeds = [{**s, "id": f"{s['id']}_{k}"} for k in range(3) for s in base if s["phenomenon"] != "non_en_multistep_reasoning"]
    seeds += [{"id": f"math_{i}", "phenomenon": "non_en_multistep_reasoning", "language": "sw", "verification_type": "exact", "corpus_index": i,
               "prompt": corpus[i]["text"]["sw"], "ground_truth": corpus[i]["answer"]} for i in range(4)]
    (tmp_path / "seeds.json").write_text(json.dumps(seeds))
    (tmp_path / "mission.md").write_text("ok")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = json.load(open("models.json"))
    for c in cfg["models"].values():
        c.update(base_url=f"http://127.0.0.1:{srv.server_port}/v1", model_id="fake", rpm=None)
        c.pop("api_key_env", None)
    f = tmp_path / "models.json"
    f.write_text(json.dumps(cfg))
    try:
        p = subprocess.run([sys.executable, "scripts/check_setup.py", "--models", str(f)], capture_output=True, text=True)
        assert p.stdout.count("[OK]") >= 4, p.stdout + p.stderr
        p = subprocess.run([sys.executable, "run.py", "--pilot", "--models", str(f), "--run-dir", str(tmp_path / "r"),
                            "--seeds", str(tmp_path / "seeds.json"), "--mission", str(tmp_path / "mission.md"),
                            "--corpus", "examples/math_parallel_mock.json"], capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
    finally:
        srv.shutdown()
    rep = (tmp_path / "r/REPORT.md").read_text()
    assert "PILOT 執行" in rep and "基礎設施錯誤（未計分）：0" in rep and "classifier_route" not in rep


def test_formula_extraction_tolerates_messy_output():
    from mlroute.formula import extract
    env = {"n1": 16, "n2": 2}
    good = "(n1 - 3 - 4) * n2"
    for text in ('{"formula": "%s"}' % good, 'use {n1} and \\frac{1}{2}\n```json\n{"formula": "total = %s = 18"}\n```' % good, '{"formula": "(n1 − 3 − 4) × n2"}'):
        assert evaluate(extract(text, env, 18), env)[0] == 18
    for text, why in (('{"formula": "n1 * n2"}', "gives 32"), ('{"formula": "n9 + 1"}', "unknown name"), ('{"formula": "9 * 2"}', "must use the names"), ("none", "no JSON")):
        with pytest.raises(ValueError, match=why):
            extract(text, env, 18)


def test_quoted_phrases():
    from mlroute.textutil import quoted
    assert quoted("長輩說「有空再來坐喔！」") == quoted("他說『有空再來坐喔』是什麼意思") == {"有空再來坐喔"}


def test_decisions_compare_with_baseline_not_resample():
    c = {**card("a", -.2, -.4, -.05), "vs_control": (.4, .2, .6, 40)}  # 贏過溫度較高的重抽，但輸給母語
    assert rebalance([c], POLICY)["promoted"] == []


def test_stratified_samples_cover_every_cell():
    from mlroute.report import stratified
    pool = [{"cell": "a", "i": i} for i in range(50)] + [{"cell": "b", "i": 0}, {"cell": "c", "i": 0}]
    got = stratified(pool, 6, random.Random(0))
    assert {s["cell"] for s in got} == {"a", "b", "c"} and len(got) == 6


def test_slow_model_does_not_starve_fast_model(tmp_path):
    from mlroute.pipeline import Pipeline
    import time
    cfg = json.load(open("models.json"))
    for m in ("qwen", "llama"):
        cfg["models"][m]["concurrency"] = 4
    p = Pipeline(MockLLM(cfg["models"]), cfg, json.load(open("plan.json")), [], [], None, tmp_path, 4, True)
    fast_done = []

    async def fn(item):
        m, i = item
        await asyncio.sleep(.1 if m == "llama" else .01)
        if m == "qwen":
            fast_done.append(time.perf_counter())
        return {"key": item}
    items = [("llama", i) for i in range(20)] + [("qwen", i) for i in range(20)]
    t = time.perf_counter()
    assert asyncio.run(p.by_model(items, fn, lambda x: x[0])) == []
    assert max(fast_done) - t < .2 and len(fast_done) == 20  # 快的模型不必等慢的


def test_translate_keeps_code_verbatim_and_never_asks_culture_for_code():
    class Seq(Spy):
        async def _call(self, model, messages, *a):
            self.seen.append(messages[-1]["content"])
            return Completion(["Write `f`.", "```python\ndef f():\n    return 1\n```\nIt calls `f`.", "它會呼叫 `f`。"][len(self.seen) - 1])
    c = Case(id="c", phenomenon="code_switching_drift", verification_type="code", prompt="寫 `f`")
    spy = Seq()
    out = asyncio.run(run_job(spy, Job(case_id="c", case_hash="h", model="m", strategy="always_translate"), c))
    assert out["answer"] == "```python\ndef f():\n    return 1\n```\n\n它會呼叫 `f`。"
    assert "def f" not in spy.seen[2] and "`f`" in spy.seen[2]  # 只翻說明，但保留函式名稱
    spy = Spy()
    c = Case(id="c", phenomenon="cultural_idiom_loss", verification_type="rubric", prompt="「再約」是什麼意思")
    asyncio.run(run_job(spy, Job(case_id="c", case_hash="h", model="m", strategy="always_translate"), c))
    assert "Do not write code" in "".join(spy.seen) and "python" not in "".join(spy.seen)
