"""下載並對齊多語平行數學題。

  uv run python scripts/prepare_math.py                 下載、對齊、寫入 data/math_parallel.json
  uv run python scripts/prepare_math.py --list          列出可用題目（英文與繁中）
  uv run python scripts/prepare_math.py --pick 3 8 21   把選中的題目寫進 seeds/seed_benchmark.json

來源：MGSM / MGSM-Rev2（CC BY-SA 4.0）、AfriMGSM（約魯巴語）、
GSM8K-Hi（印地語，CC BY 4.0）。"""
import argparse
import json
import sys
from pathlib import Path
import httpx
from opencc import OpenCC

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from mlroute.expand import math_languages, usable  # noqa: E402
from mlroute.textutil import normalize_digits, numbers, shared_numbers  # noqa: E402

OUT, SEEDS = ROOT / "data/math_parallel.json", ROOT / "seeds/seed_benchmark.json"
EN = "https://raw.githubusercontent.com/google-research/url-nlp/main/mgsm/mgsm_en.tsv"
REV2 = "https://raw.githubusercontent.com/google-research-datasets/MGSM-Rev2/main/MGSM-Rev2/mgsm_{}.tsv"
HF = "https://datasets-server.huggingface.co/rows?dataset={}&config={}&split=test&offset={}&length={}"
# 語言: (資料集, config)。都是 GSM8K 測試集的前 250 題，順序相同；下面會再逐題核對答案。
HF_SETS = {"yo": ("masakhane/afrimgsm", "yor"), "hi": ("nvidia/GSM8K-Hi", "default")}


def tsv(text):
    rows = [line.split("\t") for line in text.splitlines() if line.strip()]
    return [(q, normalize_digits(a).replace(",", "").strip()) for q, a, *_ in rows]


def final_answer(row):
    """有的資料集只給數字，有的給完整解法並以 #### 標出答案。"""
    text = str(row["answer_number"] if row.get("answer_number") is not None else row["answer"]).split("####")[-1]
    found = numbers(text)
    return found[-1] if found else "nan"


def fetch(http):
    get = lambda u: http.get(u).raise_for_status()
    data = {"en": tsv(get(EN).text), **{x: tsv(get(REV2.format(x)).text) for x in ("zh", "bn", "sw")}}
    for lang, (name, config) in HF_SETS.items():
        rows = [r["row"] for off, n in ((0, 100), (100, 100), (200, 50)) for r in get(HF.format(name, config, off, n)).json()["rows"]]
        data[lang] = [(r["question"], final_answer(r)) for r in rows]
    return data


def align(data):
    to_tw, out, dropped = OpenCC("s2twp"), [], {"答案不一致": 0, "答案不是整數": 0}
    mismatch = {}
    sizes = {k: len(v) for k, v in data.items()}
    if len(set(sizes.values())) != 1:
        raise SystemExit(f"各語言題數不同，無法對齊：{sizes}")
    for i, row in enumerate(zip(*data.values())):
        if len({float(a) for _, a in row}) != 1:
            dropped["答案不一致"] += 1
            for k, (_, a) in zip(data, row):
                if float(a) != float(row[0][1]):
                    mismatch[k] = mismatch.get(k, 0) + 1
            continue
        if not row[0][1].isdigit():
            dropped["答案不是整數"] += 1
            continue
        text = {"zh-TW" if k == "zh" else k: to_tw.convert(q) if k == "zh" else q for k, (q, _) in zip(data, row)}
        out.append({"index": i, "answer": row[0][1], "text": text})
    if mismatch:
        print(f"與英文版答案不同的題數：{mismatch}")
        if max(mismatch.values()) > 25:
            raise SystemExit("某個語言有超過一成的答案對不上，可能順序不同，停止以免配錯題")
    return out, dropped


def pick(corpus, idx, langs):
    by = {b["index"]: b for b in corpus}
    chosen = []
    for i in idx:  # 題號不可用時，改用後面最近的可用題
        alt = next((k for k in sorted(by, key=lambda k: (k < i, abs(k - i))) if k not in chosen), None)
        if alt is None:
            raise SystemExit("可用題數不足")
        if alt != i:
            print(f"題號 {i} 不可用，改用 {alt}")
        chosen.append(alt)
    idx = chosen
    seeds = [s for s in json.loads(SEEDS.read_text(encoding="utf-8")) if s["phenomenon"] != "non_en_multistep_reasoning"]
    for n, i in enumerate(idx):
        lang = langs[n % len(langs)]
        seeds.append({"id": f"math_{i:03d}_{lang}", "phenomenon": "non_en_multistep_reasoning", "language": lang, "corpus_index": i,
                      "prompt": by[i]["text"][lang], "verification_type": "exact", "ground_truth": by[i]["answer"],
                      "expected_failure_mode": "沒讀懂題目中的數量關係，因此列錯算式"})
    SEEDS.write_text(json.dumps(seeds, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已寫入 {len(idx)} 題數學種子，種子總數 {len(seeds)}（需 20–30）")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--list", action="store_true")
    a.add_argument("--pick", type=int, nargs="+")
    args = a.parse_args()
    if args.list or args.pick:
        if not OUT.exists():
            raise SystemExit("請先執行 uv run python scripts/prepare_math.py")
        corpus = json.loads(OUT.read_text(encoding="utf-8"))
        langs = math_languages(json.loads((ROOT / "plan.json").read_text(encoding="utf-8")))
        corpus = usable(corpus, langs)
        if args.pick:
            return pick(corpus, args.pick, langs[1:])
        for b in corpus:
            print(f"[{b['index']}] 答案 {b['answer']}，可替換數字 {shared_numbers(b['text'])}\n  {b['text']['en']}\n  {b['text']['zh-TW']}\n")
        return
    with httpx.Client(timeout=60, follow_redirects=True) as http:
        corpus, dropped = align(fetch(http))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(corpus, ensure_ascii=False, indent=1), encoding="utf-8")
    langs = math_languages(json.loads((ROOT / "plan.json").read_text(encoding="utf-8")))
    print(f"對齊 {len(corpus)} 題，排除 {dropped}。其中 {len(usable(corpus, langs))} 題可用於 {langs}")


if __name__ == "__main__":
    main()
