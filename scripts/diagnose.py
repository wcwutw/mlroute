"""檢查某個「模型/組合」為什麼失敗。
用法：uv run python scripts/diagnose.py runs/final qwen/math_yo llama/culture_zh"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

out = Path(sys.argv[1]) / "outputs"
rows = lambda f: [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
cases = {c["id"]: c for c in json.loads((out / "expanded_cases.json").read_text(encoding="utf-8"))}
verdicts = {v["key"]: v for f in out.glob("verdicts_*.jsonl") for v in rows(f)}
by = defaultdict(list)
for p in rows(out / "predictions.jsonl"):
    if p["key"] in verdicts and p["job"]["case_id"] in cases:
        c = cases[p["job"]["case_id"]]
        by[p["job"]["model"], c["cell"], p["job"]["strategy"]].append((c, p, verdicts[p["key"]]))
ok = lambda r: f"{sum(v['passed'] for *_, v in r)}/{len(r)}"
for target in sys.argv[2:]:
    model, cell = target.split("/")
    print(f"\n######## {target}")
    if cell.startswith("math"):
        print("同題英文版答對:", ok(by[model, "math_en", "baseline"]))
    for (m, c, s), r in sorted(by.items()):
        if (m, c) == (model, cell):
            print(f"{s}: 答對 {ok(r)}，語言正確 {sum(v['lang_ok'] for *_, v in r)}/{len(r)}，失敗類型", dict(Counter(v["failure_type"] for *_, v in r if not v["passed"])))
    for s in ("baseline", "always_translate"):
        for c, p, v in [x for x in by[model, cell, s] if not x[2]["passed"]][:2]:
            print(f"\n--- {s}｜{c['id']}｜{v['failure_type']}｜{v['detail'][:120]}")
            print("題目:", c["prompt"][:300])
            if p["extra"].get("translated_question"):
                print("模型的翻譯:", p["extra"]["translated_question"][:300])
            print("標準:", c["ground_truth"] or c["required_concepts"])
            a = p["answer"]
            print("回答:", a if len(a) < 500 else a[:250] + " ……（略）…… " + a[-250:])
