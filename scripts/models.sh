#!/usr/bin/env bash
# Tải mô hình embedding 384 chiều vào ./models (một lần). Cần Python + pip.
set -euo pipefail
cd "$(dirname "$0")/.."
DEST=models/paraphrase-multilingual-MiniLM-L12-v2
if [ -f "$DEST/config.json" ] && ls "$DEST"/*.safetensors >/dev/null 2>&1; then echo "Mô hình đã có: $DEST"; exit 0; fi
python -m pip install -q huggingface_hub
python - <<PY
from huggingface_hub import snapshot_download
snapshot_download("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
  local_dir="$DEST",
  allow_patterns=["config.json","tokenizer*","sentencepiece*","special_tokens_map.json","modules.json","sentence_bert_config.json","1_Pooling/*","model.safetensors"])
PY
du -sh "$DEST"
