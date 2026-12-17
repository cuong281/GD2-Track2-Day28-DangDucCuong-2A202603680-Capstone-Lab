#!/usr/bin/env bash
# Sinh virtual key LiteLLM có ngân sách cho từng service, ghi vào .env. Idempotent: không sinh lại key đã có.
set -euo pipefail
cd "$(dirname "$0")/.."; set -a; . ./.env; set +a
L=http://127.0.0.1:28108
gen(){  # tên_biến alias ngân_sách_USD models_json
  grep -q "^$1=.\+" .env && { echo "có sẵn: $1"; return; }
  key=$(MK="$LITELLM_MASTER_KEY" python -c "
import os,json,urllib.request,sys
b={'key_alias':'$2','max_budget':$3,'models':$4}
r=urllib.request.Request('$L/key/generate',data=json.dumps(b).encode(),headers={'Authorization':'Bearer '+os.environ['MK'],'Content-Type':'application/json'})
print(json.load(urllib.request.urlopen(r,timeout=30))['key'])")
  sed -i "/^$1=/d" .env; echo "$1=$key" >> .env; echo "đã tạo: $1 (alias $2, ngân sách $3 USD)"
}
gen KEY_AGENT_API agent-api 1.0 '["llm","embed"]'
gen KEY_RESEARCH research-agent 0.5 '["llm","embed"]'
gen KEY_PIPELINE pipeline 0.1 '["embed"]'
gen KEY_MCP_KNOWLEDGE mcp-knowledge 0.1 '["embed"]'
