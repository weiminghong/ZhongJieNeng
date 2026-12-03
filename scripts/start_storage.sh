#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export CECEP_DB_PATH="${CECEP_DB_PATH:-$ROOT/runtime/data/cecep.sqlite3}"
export TMPDIR="$ROOT/runtime/tmp"
export XDG_CACHE_HOME="$ROOT/runtime/cache"
export PIP_CACHE_DIR="$ROOT/runtime/cache/pip"
export CECEP_ML_WORKER=0
export CECEP_AGENT_WORKER=0
export CECEP_ENERGY_DB_PATH="${CECEP_ENERGY_DB_PATH:-$ROOT/runtime/data/energy.sqlite3}"
export CECEP_ENERGY_KNOWLEDGE_DB_PATH="${CECEP_ENERGY_KNOWLEDGE_DB_PATH:-$ROOT/runtime/data/energy_knowledge.sqlite3}"
export CECEP_AUTH_REQUIRED="${CECEP_AUTH_REQUIRED:-1}"
export CECEP_AGENT_ROOT="$ROOT/runtime/agent"
# Embedding assets are prepared and verified on this server, never auto-downloaded by API requests.
export CECEP_KNOWLEDGE_EMBED_BACKEND="${CECEP_KNOWLEDGE_EMBED_BACKEND:-fastembed}"
export CECEP_KNOWLEDGE_EMBED_MODEL="${CECEP_KNOWLEDGE_EMBED_MODEL:-BAAI/bge-small-zh-v1.5}"
export CECEP_KNOWLEDGE_EMBED_CACHE="${CECEP_KNOWLEDGE_EMBED_CACHE:-$ROOT/runtime/cache/fastembed}"
if [[ "$CECEP_KNOWLEDGE_EMBED_BACKEND" == fastembed && "$CECEP_KNOWLEDGE_EMBED_MODEL" == BAAI/bge-small-zh-v1.5 ]]; then
  export CECEP_KNOWLEDGE_EMBED_REVISION="${CECEP_KNOWLEDGE_EMBED_REVISION:-46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59}"
  export CECEP_KNOWLEDGE_EMBED_PATH="${CECEP_KNOWLEDGE_EMBED_PATH:-$CECEP_KNOWLEDGE_EMBED_CACHE/models--Qdrant--bge-small-zh-v1.5/snapshots/$CECEP_KNOWLEDGE_EMBED_REVISION}"
fi
export CECEP_ML_ROOT="$ROOT/runtime/ml"
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 MKL_NUM_THREADS=4 NUMEXPR_NUM_THREADS=4
mkdir -p "$TMPDIR" "$XDG_CACHE_HOME" "$(dirname "$CECEP_DB_PATH")"
exec 9>"$ROOT/runtime/storage-api.lock"
flock --nonblock 9 || { echo 'storage API already running' >&2; exit 1; }
"$ROOT/.venv/bin/python" -m cecep_console.storage init
exec "$ROOT/.venv/bin/python" -m cecep_console.server --host "${CECEP_API_HOST:-0.0.0.0}" --port "${CECEP_API_PORT:-8503}"
