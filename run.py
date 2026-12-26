"""單一入口。
  uv run python run.py --mock                        離線測試，不用 GPU 或 API
  uv run python run.py --pilot --run-dir runs/pilot  小規模試跑
  uv run python run.py --check                       只檢查輸入與 judge 校準，不啟動管線
  uv run python run.py --run-dir runs/final          正式執行"""
import argparse
import asyncio
import json
import os
from pathlib import Path
from classifier_adapter import MockClassifier, PaperClassifier
from mlroute.contracts import Case
from mlroute.expand import MATH, rule_check
from mlroute.llm import HTTPClient, MockLLM
from mlroute.pipeline import CLF, Pipeline, lock_inputs
from mlroute.verify import Verifier


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def adapter_ready():
    return "raise NotImplementedError" not in Path("classifier_adapter.py").read_text(encoding="utf-8")


def preflight(args, cfg, plan, seeds, corpus):
    """正式執行前擋下未完成的人工輸入，避免燒掉額度才發現。"""
    bad = []
    for p in (args.mission, args.plan, args.seeds):
        if (n := Path(p).read_text(encoding="utf-8").count("TODO")):
            bad.append(f"{p} 還有 {n} 個 TODO")
    if not 20 <= len(seeds) <= 30:
        bad.append(f"種子需 20–30 題，目前 {len(seeds)} 題")
    if len({s.id for s in seeds}) != len(seeds):
        bad.append("種子 id 重複")
    for s in seeds:
        if "TODO" not in s.model_dump_json() and (why := rule_check(s)):
            bad.append(f"種子 {s.id}: {why}")
    for p in sorted({c["phenomenon"] for c in plan["round_1_breadth_scan"]["cells"]}):
        if not any(s.phenomenon == p for s in seeds):
            bad.append(f"現象 {p} 沒有種子")
    if not corpus and any(c["phenomenon"] == MATH for c in plan["round_1_breadth_scan"]["cells"]):
        bad.append("找不到數學平行語料，請執行 uv run python scripts/prepare_math.py")
    roles = cfg["roles"]
    for m in sorted({*plan["round_1_breadth_scan"]["models"], roles["expander"], roles["critic"], *roles["judges"]}):
        c = cfg["models"][m]
        if "REPLACE" in c["model_id"]:
            bad.append(f"models.json 的 {m}.model_id 未設定")
        if c.get("api_key_env") and not os.environ.get(c["api_key_env"]):
            bad.append(f"環境變數 {c['api_key_env']} 未設定")
    if CLF in plan["round_1_breadth_scan"]["repair_strategies"] and not adapter_ready():
        bad.append("classifier_adapter.py 尚未完成；若暫時不用，請從 plan.json 的 repair_strategies 移除 classifier_route")
    if bad:
        raise SystemExit("啟動前檢查未通過：\n- " + "\n- ".join(bad))


async def check(cfg, plan, seeds):
    client = HTTPClient(cfg["models"])
    try:
        v = Verifier(client, cfg["roles"]["judges"], plan["verification"]["min_judge_accuracy"])
        for s in [s for s in seeds if s.verification_type == "rubric"]:
            good, bad = await v.accepts(s, s.good_answer), await v.accepts(s, s.bad_answer)
            print(("[OK]  " if good and not bad else "[請修改] ") + s.id + ("" if good else "：好答案被判錯") + ("：壞答案被判對" if bad else ""))
    finally:
        await client.close()
    print("\n輸入格式都通過。文化題若有 [請修改]，請調整後再檢查；全部 OK 就可以 commit 並正式執行。")


async def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--mock", action="store_true")
    a.add_argument("--pilot", action="store_true", help="每個組合只跑 10 + 5 題")
    a.add_argument("--check", action="store_true", help="鎖定前檢查：輸入是否完整、judge 能否分辨種子的好壞答案")
    a.add_argument("--run-dir")
    a.add_argument("--workers", type=int, default=48)
    a.add_argument("--mission", default="mission.md")
    a.add_argument("--plan", default="plan.json")
    a.add_argument("--models", default="models.json")
    a.add_argument("--seeds")
    a.add_argument("--corpus")
    args = a.parse_args()
    args.seeds = args.seeds or ("examples/seed_mock.json" if args.mock else "seeds/seed_benchmark.json")
    args.corpus = args.corpus or ("examples/math_parallel_mock.json" if args.mock else "data/math_parallel.json")
    run_dir = Path(args.run_dir or ("runs/mock" if args.mock else "runs/pilot" if args.pilot else "runs/final"))
    cfg, plan, seeds = read(args.models), read(args.plan), [Case(**x) for x in read(args.seeds)]
    corpus = read(args.corpus) if Path(args.corpus).exists() else []
    strats = plan["round_1_breadth_scan"]["repair_strategies"]
    if args.pilot:
        plan["expansion"]["salt"] = "pilot"  # 試跑與正式執行使用不同題目
    if not args.mock:
        preflight(args, cfg, plan, seeds, corpus)
    if args.check:
        return await check(cfg, plan, seeds)
    if args.pilot:
        for c in plan["round_1_breadth_scan"]["cells"]:
            c.update(r1=10, r2=5)
        plan["benchmark_jobs"] = 32
    inputs = [args.mission, args.plan, args.seeds, args.models, "prompts.json"] + ([args.corpus] if corpus else [])
    lock, resumed = lock_inputs(inputs, run_dir, f"{args.pilot}-{sorted(strats)}")
    client = MockLLM(cfg["models"]) if args.mock else HTTPClient(cfg["models"])
    clf = MockClassifier() if args.mock else PaperClassifier()
    try:
        await Pipeline(client, cfg, plan, seeds, corpus, clf, run_dir, args.workers, args.mock, args.pilot).run(lock, resumed)
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
