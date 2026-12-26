"""批改抽查與案例抽樣。

  uv run python scripts/audit.py sample runs/final        抽 20 題，寫入 audit_sheet.csv（不顯示系統判定）
  uv run python scripts/audit.py score  runs/final        填完 human 欄（1 對 / 0 錯）後計算一致率
  uv run python scripts/audit.py demo   runs/final -n 6   隨機抽「修復前後」案例"""
import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mlroute.report import sample_md, stratified  # noqa: E402


def main():
    a = argparse.ArgumentParser()
    a.add_argument("cmd", choices=["sample", "score", "demo"])
    a.add_argument("run_dir", type=Path)
    a.add_argument("-n", type=int)
    a.add_argument("--seed", type=int)
    args = a.parse_args()
    out, sheet, rng = args.run_dir / "outputs", args.run_dir / "audit_sheet.csv", random.Random(args.seed)
    if args.cmd == "demo":
        pool = json.loads((out / "before_after.json").read_text(encoding="utf-8"))
        print("\n".join(line for s in stratified(pool, args.n or 6, rng) for line in sample_md(s)))
        return
    verdicts = {}
    for f in out.glob("verdicts_*.jsonl"):
        verdicts.update({r["key"]: r for r in map(json.loads, f.read_text(encoding="utf-8").splitlines())})
    if args.cmd == "score":
        with sheet.open(encoding="utf-8-sig", newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["human"].strip() in ("0", "1")]
        if not rows:
            raise SystemExit(f"請先在 {sheet} 的 human 欄填 1 或 0")
        by = {}
        for r in rows:
            sys_ok, human = verdicts[r["key"]]["passed"], r["human"].strip() == "1"
            d = by.setdefault(r["cell"], [0, 0, 0])
            d[0] += 1
            d[1] += (not sys_ok) and human
            d[2] += sys_ok and not human
        for cell, (n, fr, fa) in sorted(by.items()):
            print(f"{cell}: {n} 題，誤殺 {fr}，誤放 {fa}")
        wrong = sum(x[1] + x[2] for x in by.values())
        print(f"合計一致 {len(rows) - wrong}/{len(rows)}")
        return
    if sheet.exists():
        raise SystemExit(f"{sheet} 已存在；若要重抽請先自行移除")
    cases = {c["id"]: c for c in json.loads((out / "expanded_cases.json").read_text(encoding="utf-8"))}
    preds = [json.loads(x) for x in (out / "predictions.jsonl").read_text(encoding="utf-8").splitlines()]
    preds = [p for p in preds if p["key"] in verdicts and cases[p["job"]["case_id"]]["cell"] != "math_en" and p["job"]["strategy"] != "classifier_route"]
    by = {}
    for p in preds:
        by.setdefault(cases[p["job"]["case_id"]]["cell"], []).append(p)
    n, picked = args.n or 20, []
    weights = {c: 2 if c.startswith("culture") else 1 for c in by}  # 文化題風險最高，抽兩倍
    for cell, ps in sorted(by.items()):
        picked += rng.sample(ps, min(len(ps), max(1, round(n * weights[cell] / sum(weights.values())))))
    with sheet.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "cell", "question", "reference", "answer", "human", "note"])
        for p in picked:
            c = cases[p["job"]["case_id"]]
            w.writerow([p["key"], c["cell"], c["prompt"], c["ground_truth"] or "；".join(c["required_concepts"]) or c["tests"], p["answer"], "", ""])
    print(f"已寫入 {sheet}，共 {len(picked)} 題。請在 human 欄填 1（對）或 0（錯）")


if __name__ == "__main__":
    main()
