# 多語系 LLM 推理失效評測與自動路由修復 Multi-Agent 系統
 
對於 7–8B 的小模型，在不同資源等級的語言、不同類型的任務上，「翻譯成英文再作答」和「直接用原語言作答」，哪一種準確度較高？
這個系統自動出題、推理、批改、嘗試修復，再根據第一輪證據淘汰無效分支，把算力集中到最有潛力的方向，並在新題目上驗證。
 
**結果：[`REPORT.md`](REPORT.md)**（由程式自動產生，數字與結論都沒有人工修改）
 
## 環境設定
 
需求：Linux、Python 3.10 以上、[uv](https://docs.astral.sh/uv/)。完整執行另需 NVIDIA GPU（單張 24GB）與 OpenAI API key。
 
```bash
# 主程式
uv sync
 
# 模型伺服器（獨立環境，避免套件衝突）
uv venv .venv-vllm --python 3.12
uv pip install --python .venv-vllm "vllm==0.8.5.post1" --exclude-newer 2025-05-10
```
 
## 執行
 
```bash
# 離線測試，不用 GPU 或 API，不到一分鐘
uv run pytest -q
uv run python run.py --mock
 
# 完整執行
bash scripts/serve.sh                       # 另開終端機；首次會自動下載兩個模型
export OPENAI_API_KEY=...
uv run python scripts/check_setup.py        # 確認模型與 API 都就緒
uv run python run.py --run-dir runs/my_run  # 單一指令；中斷後執行同一指令即可續傳
```
 
## 架構
 
```text
mission.md  plan.json  seeds/          ← 人工（階段一），啟動時記錄 hash 並鎖定
        │
        ▼  以下全自動
Judge 校準 → 擴增與防呆 → 加速比實測 → 母語 baseline
        → Round 1 廣度掃描 → 錯誤歸因 → Auto-Rebalance → Round 2（新題目）→ REPORT.md
```
 
| Agent / 模組 | 檔案 | 責任 |
|---|---|---|
| Contract | `mlroute/contracts.py` | 模組間唯一的共用型別 |
| Expansion & Critic Agent | `mlroute/expand.py`、`formula.py` | 平行出題；公式代回驗證、參考解執行、盲答共識檢查、獨立審題 |
| Inference Engine | `mlroute/scheduler.py`、`llm.py`、`store.py` | 每模型獨立 worker pool、限流、退避重試、呼叫上限、斷點續傳 |
| Healing Agent | `mlroute/strategies.py`、`classifier_adapter.py` | 翻譯、詞彙錨定、論文 classifier 路由（選用，本次未啟用） |
| Verification Agent | `mlroute/verify.py` | 比對數字、執行測試、校準過的 judge 與信心值 |
| Rebalance Agent | `mlroute/rebalance.py` | Bootstrap 信賴區間剪枝、top-k、假設判定；純程式，不用 LLM |
| Report Generator | `mlroute/pipeline.py`、`report.py` | 證據卡、決策日誌、報告 |
 
### 主要設計決定
- **驗收以規則優先。** 數學比對數字，程式執行測試；只有文化題使用 judge，且 judge 要先通過種子題的好壞答案校準。
- **策略與母語作答直接比較**，溫度相同，並在全部題目上比較，因此同時看得到「修好」與「改壞」。
- **Round 2 使用沒看過的題目**，同一原題的變異不會跨輪，避免擇優造成的高估。
- **剪枝看信賴區間**，不直接用平均值，避免把雜訊當成效果。
 
## 產物
 
| 路徑 | 內容 |
|---|---|
| `runs/final/evidence/` | 每個分支的證據卡 |
| `runs/final/outputs/rebalance_log.json` | 剪枝與晉級的理由 |
| `runs/final/outputs/expanded_cases.json`、`expansion.jsonl` | 通過的題目，以及每題的淘汰原因 |
| `runs/final/outputs/predictions.jsonl`、`verdicts_*.jsonl` | 全部回答與判定 |
| `runs/final/outputs/before_after.json` | 修復前後對照 |
 
## AI 模型／工具與算力資源
 
| 用途 | 資源 | `REPORT.md` 中的代號 |
|---|---|---|
| 受測模型、審題 | Qwen/Qwen2.5-7B-Instruct-AWQ（4-bit） | `qwen` |
| 受測模型 | hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4（4-bit） | `llama` |
| 出題、judge | OpenAI API：gpt-4o（付費） | `openai` |
| 推理服務 | vLLM 0.8.5.post1 | |
| 算力 | NVIDIA TITAN RTX 24GB × 1（兩個受測模型共用） | |
| AI 輔助開發工具 | Claude | |
 
實際呼叫次數、token 用量與費用見 `REPORT.md` 第 9 節。
 
## 資料來源
- MGSM（英文）與 MGSM-Rev2（中文、孟加拉語、斯瓦希里語），CC BY-SA 4.0
- AfriMGSM（約魯巴語），`masakhane/afrimgsm`
- GSM8K-Hi（印地語），`nvidia/GSM8K-Hi`，CC BY 4.0
- 題目中的數字由系統替換
 
程式碼採 MIT 授權；`data/` 內的資料依各原始資料集授權。
 
## 執行紀錄
 
輸入鎖定前，以測試用輸入進行開發與除錯，結果不納入報告。
 