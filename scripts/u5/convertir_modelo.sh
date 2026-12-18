#!/usr/bin/env bash
# Convierte el modelo original Qwen3-4B-Instruct-2507 a OpenVINO IR INT4.
# Uso: scripts/u5/convertir_modelo.sh [origen] [destino]
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
ORIGEN="${1:-$RAIZ/models/qwen3-4b-instruct-2507-fp16}"
DESTINO="${2:-$RAIZ/models/qwen3-4b-instruct-2507-int4-ov}"
if [ -x "$RAIZ/.venv/bin/optimum-cli" ]; then
  VENV="$RAIZ/.venv"
else
  VENV="$RAIZ/.venv_u5"
fi
PYTHON="${AEC_PYTHON:-$VENV/bin/python}"
OPTIMUM="$VENV/bin/optimum-cli"

export OPENVINO_TELEMETRY_OPTOUT=1
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false

echo "Origen: $ORIGEN"
echo "Destino: $DESTINO"
echo "Comando de conversión:"
echo "  optimum-cli export openvino --model $ORIGEN --task text-generation-with-past --weight-format int4 --group-size 128 --ratio 1.0 --sym $DESTINO"
echo "Tamaño antes: $(du -sh "$ORIGEN" | cut -f1)"

"$OPTIMUM" export openvino \
  --model "$ORIGEN" \
  --task text-generation-with-past \
  --weight-format int4 \
  --group-size 128 \
  --ratio 1.0 \
  --sym \
  "$DESTINO"

echo "Tamaño después: $(du -sh "$DESTINO" | cut -f1)"
ls -lh "$DESTINO"/openvino_model.*
