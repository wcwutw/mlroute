#!/usr/bin/env bash
# 提供兩個 4-bit 模型。預設共用第 0 張 GPU（需 24GB）；
# 用 QWEN_GPU=0 LLAMA_GPU=1 可各放一張 12GB。依序啟動，避免同時搶 VRAM。
set -euo pipefail
VLLM=${VLLM:-.venv-vllm/bin/vllm}   # 可指向其他資料夾已裝好的 vLLM
QWEN=${QWEN:-Qwen/Qwen2.5-7B-Instruct-AWQ}
LLAMA=${LLAMA:-hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4}
QWEN_GPU=${QWEN_GPU:-0}
LLAMA_GPU=${LLAMA_GPU:-0}
if [ "$QWEN_GPU" = "$LLAMA_GPU" ]; then MEM=${MEM:-0.42}; else MEM=${MEM:-0.9}; fi
QWEN_MEM=${QWEN_MEM:-$MEM}
LLAMA_MEM=${LLAMA_MEM:-$MEM}   # 換成 70B 模型時需要調高
trap 'kill $(jobs -p) 2>/dev/null || true' EXIT
start() {
  CUDA_DEVICE_ORDER=PCI_BUS_ID CUDA_VISIBLE_DEVICES="$4" "$VLLM" serve "$1" --served-model-name "$2" --port "$3" --host 127.0.0.1 --gpu-memory-utilization "$5" --max-model-len 4096 --max-num-seqs 24 &
  local pid=$!
  until curl -sf "http://127.0.0.1:$3/health" >/dev/null; do
    kill -0 "$pid" || { echo "$2 啟動失敗"; exit 1; }
    sleep 3
  done
  echo "$2 ready on :$3"
}
start "$QWEN" qwen 8001 "$QWEN_GPU" "$QWEN_MEM"
start "$LLAMA" llama 8002 "$LLAMA_GPU" "$LLAMA_MEM"
wait
