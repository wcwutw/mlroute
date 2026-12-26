"""Append-only JSONL。程式中斷後重跑同一指令即可續傳。"""
import json
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, dict] = {}
        if self.path.exists():
            raw = self.path.read_text(encoding="utf-8")
            for line in raw.splitlines():
                try:
                    rec = json.loads(line)
                    self.data[rec["key"]] = rec
                except (json.JSONDecodeError, KeyError):
                    continue  # 中斷時寫到一半的行，該 job 會重跑
            if raw and not raw.endswith("\n"):
                with self.path.open("a", encoding="utf-8") as f:
                    f.write("\n")

    def __contains__(self, key):
        return key in self.data

    def get(self, key):
        return self.data.get(key)

    def put(self, rec: dict):
        self.data[rec["key"]] = rec
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
