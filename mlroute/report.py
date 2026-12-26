"""所有數字都由程式計算；不讓 LLM 寫數字。"""
import random


def pct(x):
    return f"{100 * x:.1f}%"


def ci(v):
    return f"{100 * v[0]:+.1f}pp [{100 * v[1]:+.1f}, {100 * v[2]:+.1f}]"


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] +
                     ["| " + " | ".join(str(x).replace("|", "\\|").replace("\n", " ") for x in r) + " |" for r in rows])


def build(d: dict) -> str:
    L = ["# 多語系 LLM 推理失效評測與自動路由修復報告", ""]
    if d["mock"]:
        L += ["> **MOCK 執行：以下數字為模擬資料，只用於驗證流程，不可當作實驗結果。**", ""]
    if d["pilot"]:
        L += ["> **PILOT 執行：題數很少，只用來找問題，不可當作最終結果。**", ""]
    L += [f"- 輸入鎖定 hash：`{d['lock']['hash']}`；Git commit：`{d['lock']['commit']}`",
          f"- 擴增後題數：{d['n_cases']}；種子：{d['n_seeds']}；基礎設施錯誤（未計分）：{d['n_errors']}",
          "- 所有增益都是「策略 − 母語作答」：兩者溫度相同（0），並在同一批全部題目上比較，不只看原本答錯的題目。", ""]
    if d["warnings"]:
        L += ["**注意：**", ""] + [f"- {w}" for w in d["warnings"]] + [""]
    L += ["## 摘要", ""] + summary(d) + [""]
    L += ["## 1. 假設檢驗", "",
          table(["假設", "模型", "資料", "增益（90% CI）", "結論"],
                [[f"{h['id']}：{h['text']}", h["model"], h["split"], ci(h["ci"]), f"**{h['verdict']}**"] for h in d["hypotheses"]]),
          "", "結論由事先寫在 `plan.json` 的規則判定。「證據不足」代表差距落在誤差範圍內；「無法判定」代表題目太難或太簡單，比不出差別。", "",
          "## 2. Round 2：晉級分支在新題目上的結果", ""]
    if d["r2"]:
        L += [table(["分支", "n", "母語", "策略", "Round 1 增益", "Round 2 增益（90% CI）", "修好率", "重抽碰巧修好率", "改壞率", "平均呼叫"],
                    [[c["branch"], c["n"], pct(c["baseline"]), pct(c["accuracy"]), ci(c["r1_gain"]), ci(c["vs_baseline"]),
                      pct(c["fix_rate"]), pct(c["luck_rate"]), pct(c["break_rate"]), f"{c['avg_calls']:.1f}"] for c in d["r2"]]), "",
              "Round 1 增益因擇優而偏高，以 Round 2 為準。「重抽碰巧修好率」是同一 prompt 重問一次就變對的比例，修好率要明顯高於它才有意義。"]
    else:
        L += ["沒有任何分支達到晉級條件。"]
    L += ["", "## 3. Round 1：廣度掃描", "",
          table(["分支", "n", "母語", "策略", "增益（90% CI）", "語言一致", "平均信心", "平均呼叫", "平均 token", "平均延遲 s", "決策"],
                [[c["branch"], c["n"], pct(c["baseline"]), pct(c["accuracy"]), ci(c["vs_baseline"]), pct(c["lang_ok"]),
                  f"{c['mean_confidence']:.2f}", f"{c['avg_calls']:.1f}", f"{c['avg_tokens']:.0f}", f"{c['avg_latency_s']:.2f}", c["action"]] for c in d["r1"]]),
          "", "數學題的翻譯策略以英文作答，因此「語言一致」偏低屬預期。", ""]
    L += ["## 4. 母語與翻譯的路由空間（Round 1）", ""]
    if d["routing"]:
        clf = d["with_clf"]
        L += [table(["模型 / 組合", "n", "一律母語", "一律翻譯", *(["論文 classifier", "選翻譯的比例"] if clf else []), "Oracle 上限"],
                    [[r["name"], r["n"], pct(r["native"]), pct(r["translate"]), *([pct(r["classifier"]), pct(r["rate"])] if clf else []), pct(r["oracle"])]
                     for r in d["routing"]]),
              "", "Oracle 是母語或翻譯任一答對即算對，代表逐題路由的理論上限，無法實際部署。" + ("Classifier 使用論文原權重，未重訓。" if clf else ""), ""]
    else:
        L += ["本次未測翻譯策略。", ""]
    L += ["## 5. Auto-Rebalance 決策", "",
          table(["分支", "動作", "理由"], [[x["branch"], x["action"], x["reason"]] for x in d["rebalance"]["decisions"]]),
          "", "## 6. 失敗分析", "", "母語作答的失敗類型：", "",
          table(["模型", "組合", "失敗類型", "次數"], d["failures"]), ""]
    if d["attribution"]:
        L += ["數學錯誤歸因（同一題的英文版是否答對）：", "",
              table(["模型", "組合", "英文版正確率", "母語答錯數", "英文對：沒讀懂題目", "英文也錯：推理問題"], d["attribution"]), ""]
    if d["floor"]:
        L += ["### 失敗案例：接近全錯的組合", "", "由程式隨機抽出，不是人工挑選。比較「英文原題」與「模型的翻譯」，可以看出模型是否讀懂題目。", ""]
        for x in d["floor"]:
            L += [f"#### {x['model']}/{x['cell']}｜{x['case_id']}", ""]
            for name, key in (("題目", "prompt"), ("英文原題", "english"), ("模型的翻譯", "model_translation"), ("標準答案", "gold"),
                              ("母語作答", "native"), ("翻譯後作答", "translated")):
                if x[key]:
                    L += [f"**{name}**", "", "~~~~text", clip(x[key]), "~~~~", ""]
    L += ["## 7. Judge 校準", "",
          table(["Judge", "樣本", "接受好答案", "拒絕壞答案", "平衡準確率", "採用"],
                [[j, c["n"], pct(c["good_accept"]), pct(c["bad_reject"]), pct(c["balanced_accuracy"]), c["used"]] for j, c in d["calibration"].items()]),
          "", "## 8. 擴增淘汰統計", "", table(["原因", "數量"], sorted(d["rejected"].items(), key=lambda x: -x[1])),
          "", "## 9. 吞吐量與成本", ""]
    b = d["bench"]
    L += [f"- 本次總耗時：{d['elapsed_s']:.1f} 秒" + ("（續傳執行，不含先前已完成的工作）" if d["resumed"] else ""),
          f"- 平行度：{d['parallel']}；出題與批改 {d['workers']}",
          f"- 實測加速比：**{b['speedup']:.1f}×**（以輸出 token 吞吐量計：concurrency 1 為 {b['serial_tps']:.0f} tok/s，{b['workers']} 為 {b['parallel_tps']:.0f} tok/s；各 {b['n']} 個 job，耗時 {b['serial_s']:.0f} 與 {b['parallel_s']:.0f} 秒；不使用快取）"
          if b else "- 加速比：未測", "",
          table(["模型", "成功呼叫", "重試", "輸入 token", "輸出 token", "估計 USD"], d["usage"]),
          "", "## 10. 已知偏誤與限制", "",
          "- Judge 只用於文化題，且只在少量種子題上校準。",
          "- 文化題由與 judge 相同的模型擴增並做盲答檢查，因此只保留該模型也答得出來的題目；結論只適用於這批題目。",
          "- Critic 與其中一個受測模型相同，可能影響題目篩選。",
          "- 數學題改編自公開資料集，模型可能看過原題；換數字只能部分降低影響。",
          "- 信賴區間只反映題目抽樣，且多個分支同時比較時，個別顯著結果可能出於偶然。",
          "", "## 11. 隨機抽樣：修復前後對照", "",
          "由程式隨機抽出，每個組合至少一題；範圍是修復前後至少有一次答錯的題目。", ""]
    for s in stratified(d["samples"], 8, random.Random(d["lock"]["hash"])):
        L += sample_md(s)
    return "\n".join(L) + "\n"


def summary(d):
    """由數字自動產生的重點，不經過 LLM。"""
    out, by = [], {}
    for h in d["hypotheses"]:
        by.setdefault(h["verdict"].split("（")[0], []).append(f"{h['id']}（{h['model']}）")
    out += [f"- 假設**{k}**：{'、'.join(by[k])}" for k in ("成立", "被推翻", "證據不足", "無法判定") if k in by]
    for c in d["r2"]:
        v = c["vs_baseline"]
        out.append(f"- Round 2 新題目：{c['branch']} 從 {pct(c['baseline'])} 到 {pct(c['accuracy'])}，增益 {ci(v)}，"
                   + ("在新題目上重現。" if v[1] > 0 else "區間包含 0，未能確認。"))
    if not d["r2"]:
        out.append("- 沒有策略達到晉級條件。")
    worst = min(d["r1"], key=lambda c: c["vs_baseline"][0])
    if worst["vs_baseline"][2] < 0:
        out.append(f"- 最明顯的反效果：{worst['branch']}，{ci(worst['vs_baseline'])}，已自動淘汰。")
    n = {a: sum(x["action"] == a for x in d["rebalance"]["decisions"]) for a in ("promote", "hold", "prune")}
    out.append(f"- Auto-Rebalance：{len(d['rebalance']['decisions'])} 個分支中晉級 {n['promote']}、保留 {n['hold']}、淘汰 {n['prune']}。")
    return out


def clip(t, n=700):
    return t if len(t) <= n else t[:n // 2] + "\n……（略）……\n" + t[-n // 2:]


def stratified(pool, n, rng):
    """各組合輪流抽，避免題數多的組合占滿樣本。"""
    by = {}
    for s in pool:
        by.setdefault(s["cell"], []).append(s)
    for v in by.values():
        rng.shuffle(v)
    names, out = sorted(by), []
    rng.shuffle(names)
    while len(out) < n and any(by.values()):
        for k in names:
            if by[k] and len(out) < n:
                out.append(by[k].pop())
    return out


def sample_md(s):
    ok = lambda x: "✅" if x else "❌"
    return [f"### {s['case_id']}｜{s['branch']}｜{ok(s['before_ok'])} → {ok(s['after_ok'])}", "", "**題目**", "", "~~~~text", s["prompt"], "~~~~", "",
            f"**驗收依據**：{s['gold']}", "", f"**修復前**（{s['before_type'] or 'pass'}）", "", "~~~~text", clip(s["before"]), "~~~~", "",
            f"**修復後**（{s['after_type'] or 'pass'}）", "", "~~~~text", clip(s["after"]), "~~~~", ""]
