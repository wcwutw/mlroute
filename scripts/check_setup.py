"""正式花錢之前，逐項確認環境。用法：uv run python scripts/check_setup.py [--models models.json]"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mlroute.llm import HTTPClient  # noqa: E402
from mlroute.verify import exec_code  # noqa: E402


def show(ok, name, msg=""):
    print(("[OK]  " if ok else "[未通過] ") + name + (f"：{msg}" if msg else ""))
    return ok


async def check_model(name, c):
    key = c.get("api_key_env")
    if key and not os.environ.get(key):
        return show(False, name, f"請先 export {key}=...")
    if "REPLACE" in c["model_id"]:
        r = httpx.get(c["base_url"] + "/models", headers={"Authorization": f"Bearer {os.environ.get(key or '', '')}"}, timeout=30)
        ids = sorted(m["id"] for m in r.json().get("data", [])) if r.status_code == 200 else [f"HTTP {r.status_code}"]
        return show(False, name, "請在 models.json 填入 model_id。你的 key 可用：\n    " + "\n    ".join(ids))
    cl = HTTPClient({name: c}, max_retries=1)
    try:
        out = await cl.complete(name, [{"role": "user", "content": "請只回覆：你好"}], max_tokens=64)
        return show(bool(out.text.strip()), name, repr(out.text.strip()[:60]) if out.text.strip() else "回覆是空的，請調高 min_max_tokens")
    except Exception as e:
        return show(False, name, f"{type(e).__name__}: {str(e)[:300]}")
    finally:
        await cl.close()


async def main():
    a = argparse.ArgumentParser()
    a.add_argument("--models", default="models.json")
    cfg = json.loads(Path(a.parse_args().models).read_text(encoding="utf-8"))
    ok = [show(Path("data/math_parallel.json").exists(), "數學平行語料", "" if Path("data/math_parallel.json").exists() else "請執行 uv run python scripts/prepare_math.py")]
    box = os.environ.get("SANDBOX")
    try:
        good = exec_code("def f(x): return x + 1", "assert f(1) == 2")[0] and not exec_code("def f(x): return x", "assert f(1) == 2")[0]
        ok.append(show(good, "程式執行沙箱", box or "一般子行程；建議 export SANDBOX=podman"))
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        ok.append(show(False, "程式執行沙箱", str(e)[:200]))
    for name, c in cfg["models"].items():
        ok.append(await check_model(name, c))
    print("\n全部通過。" if all(ok) else "\n請先修正未通過的項目。")
    sys.exit(not all(ok))


if __name__ == "__main__":
    asyncio.run(main())
