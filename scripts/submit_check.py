"""發布前檢查。用法：uv run python scripts/submit_check.py"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from mlroute.contracts import digest  # noqa: E402


def git(*a):
    p = subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def main():
    results = []

    def check(ok, name, fix=""):
        results.append(bool(ok))
        print(("[OK]    " if ok else "[未通過] ") + name + ("" if ok or not fix else f" → {fix}"))

    run = ROOT / "runs/final"
    text = lambda p: p.read_text(encoding="utf-8") if p.exists() else ""
    rep = text(ROOT / "REPORT.md")
    check(rep and not re.search(r"MOCK 執行|PILOT 執行", rep), "根目錄有正式執行的 REPORT.md", "執行 uv run python run.py --run-dir runs/final")
    check(rep and rep == text(run / "REPORT.md"), "REPORT.md 與 runs/final 的版本一致", "不要手動修改報告；用 runs/final/REPORT.md 覆蓋")
    m = re.search(r"擴增後題數：(\d+)", rep)
    check(m and int(m[1]) >= 200, "題數達到 200 以上")
    lock = json.loads(text(run / "lock.json") or "{}")
    files = [ROOT / f for f in lock.get("files", [])]
    check(files and all(f.exists() for f in files) and digest([lock["tag"]] + [text(f) for f in files]) == lock["hash"], "輸入檔與啟動時相同", "還原啟動後被改動的輸入檔")
    check(lock.get("commit", "n/a") != "n/a", "報告記錄了鎖定時的 commit", "執行前要先 git commit；請在 README 執行紀錄說明")
    for f in ("README.md", "mission.md", "seeds/seed_benchmark.json"):
        check("TODO" not in text(ROOT / f), f"{f} 沒有 TODO", "把 TODO 填完")
    tracked = (git("ls-files") or "").splitlines()
    need = ["REPORT.md", "README.md", "mission.md", "plan.json", "seeds/seed_benchmark.json", "uv.lock", "runs/final/outputs/predictions.jsonl",
            "runs/final/outputs/rebalance_log.json"]
    missing = [f for f in need if f not in tracked]
    check(not missing and any(f.startswith("runs/final/evidence/") for f in tracked), "必要產物都已加入 git", f"缺少 {missing or 'evidence'}")
    check(not any(f.startswith("classifier_private/") or f.endswith(".env") for f in tracked), "沒有提交私人檔案")
    leak = [f for f in tracked if (ROOT / f).is_file() and re.search(r"sk-[A-Za-z0-9_-]{20,}|nvapi-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{30,}",
                                                                    (ROOT / f).read_text(encoding="utf-8", errors="ignore"))]
    check(tracked and not leak, "沒有 API key", f"立刻撤銷該 key，並從 git 歷史移除：{leak}")
    big = [f for f in tracked if (ROOT / f).is_file() and (ROOT / f).stat().st_size > 95e6]
    check(not big, "沒有超過 GitHub 上限的大檔案", str(big))
    check(git("status", "--porcelain") == "", "所有變更都已 commit", "git add -A && git commit")
    up = git("rev-parse", "@{u}")
    check(up and up == git("rev-parse", "HEAD"), "已推送到 GitHub", "git push")
    print("\n全部通過。" if all(results) else f"\n還有 {results.count(False)} 項要處理。")
    sys.exit(not all(results))


if __name__ == "__main__":
    main()
