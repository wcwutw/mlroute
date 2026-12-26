"""純程式決策，不用 LLM，因此同樣的證據必得同樣的決定。"""
import random


def paired_ci(treat: dict, control: dict, groups=None, n_boot=2000, alpha=0.1, seed=0):
    """Paired bootstrap，以「原題」為抽樣單位（同一原題的變異不算獨立樣本）。
    回傳 [平均差, 下界, 上界, 題數]。"""
    ids = sorted(treat.keys() & control.keys())
    if not ids:
        return [0.0, -1.0, 1.0, 0]
    clusters: dict = {}
    for i in ids:
        clusters.setdefault(groups[i] if groups else i, []).append(int(treat[i]) - int(control[i]))
    cl = [(sum(v), len(v)) for v in clusters.values()]
    rng, boots = random.Random(seed), []
    for _ in range(n_boot):
        s = rng.choices(cl, k=len(cl))
        boots.append(sum(x for x, _ in s) / sum(n for _, n in s))
    boots.sort()
    return [sum(x for x, _ in cl) / len(ids), boots[int(n_boot * alpha / 2)], boots[int(n_boot * (1 - alpha / 2)) - 1], len(ids)]


def rebalance(cards: list[dict], policy: dict) -> dict:
    """cards 只能來自 Round 1。剪掉幾乎不可能達標的，再依「增益 − 成本懲罰」取 top-k；
    同一個「模型 × 組合」最多晉級一種策略，避免預算集中在幾乎相同的方向。"""
    thr, k, lam = policy["prune_threshold_improvement"], policy["top_k_branches_for_round_2"], policy["cost_penalty_per_extra_call"]
    decisions, alive = [], []
    for c in cards:
        assert c["split"] == "r1", "Round 2 資料不可用於選擇分支"
        gain, lo, hi, n = c["vs_baseline"]
        d = {x: c[x] for x in ("branch", "model", "cell", "strategy")}
        d.update(gain=gain, ci=[lo, hi], n=n, score=gain - lam * (c["avg_calls"] - 1))
        if hi < thr:
            d.update(action="prune", reason=f"90% CI 上界 {hi:+.3f} 低於門檻 {thr:+.3f}")
        elif gain <= 0:
            d.update(action="prune", reason=f"平均增益 {gain:+.3f} 不為正，且成本高於母語作答")
        else:
            alive.append(d)
        decisions.append(d)
    alive.sort(key=lambda d: (-d["score"], d["branch"]))
    promoted, used = [], set()
    for i, d in enumerate(alive):
        if (d["model"], d["cell"]) in used:
            d.update(action="hold", reason="同一模型與組合已有更好的策略晉級")
        elif len(promoted) < k:
            used.add((d["model"], d["cell"]))
            promoted.append(d)
            d.update(action="promote", reason=f"成本調整後分數 {d['score']:+.3f}，進入 Round 2")
        else:
            d.update(action="hold", reason=f"未達剪枝標準，但排名第 {i + 1}，預算已分配完")
    return {"policy": policy, "decisions": decisions, "promoted": promoted}


def judge_hypothesis(direction: str, ci: list, margin: float = 0.1) -> str:
    """依 90% CI 判定事先寫好的假設。"""
    _, lo, hi, _ = ci
    if direction == "greater":
        return "成立" if lo > 0 else "被推翻" if hi < 0 else "證據不足"
    if direction == "less":
        return "成立" if hi < 0 else "被推翻" if lo > 0 else "證據不足"
    if direction == "no_difference":
        return "成立" if -margin < lo and hi < margin else "被推翻" if lo > margin or hi < -margin else "證據不足"
    raise ValueError(f"未知的 direction: {direction}")
