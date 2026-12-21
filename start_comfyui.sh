#!/bin/bash
# Con `sh` (dash) ricade in bash: lo script usa array.
[ -n "${BASH_VERSION:-}" ] || exec bash "$0" "$@"
# start_comfyui.sh — avvio STANDALONE di ComfyUI (alternativa al passo 8 di start_ai_stack.sh)
#
# EGPU-05: ComfyUI viene fissato alla GPU del ruolo ORCHESTRA_COMFY_ROLE (main = 3090,
# aux = 4060; default main) tramite CUDA_VISIBLE_DEVICES=<UUID>. Sulla 3090 il VAE resta
# su GPU; sulle GPU piccole restano i flag storici (--lowvram --cpu-vae).
# --disable-cuda-malloc (17/12/2026): senza, LTX-2.3 GGUF sulla 3090 si chiude con
# 'CUDA error: invalid argument' in CUDAMallocAsyncAllocator (stessa opzione di ai-tools).
# Variabili opzionali: ORCHESTRA_COMFY_ROLE, ORCHESTRA_GPU_MAIN/AUX (UUID), COMFY_EXTRA_ARGS.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Definita qui perche' la libreria GPU, se manca, trova il programma di sistema `info` e stampa messaggi senza senso.
info() { echo "[info] $*"; }
[ -f "$SCRIPT_DIR/orchestra.env" ] && . "$SCRIPT_DIR/orchestra.env"
if [ -f "$SCRIPT_DIR/document-ai/scripts/orchestra_gpu_env.sh" ]; then
    . "$SCRIPT_DIR/document-ai/scripts/orchestra_gpu_env.sh"
    detect_gpu_roles
    comfyui_gpu_setup --lowvram
else
    echo "[warn] libreria GPU non trovata: flag storici, GPU predefinita" >&2
    COMFY_MEM_ARGS=(--lowvram --cpu-vae)
fi

# Controlli prima dell'avvio (21/12/2026): porta gia' usata e memoria delle GPU occupata dai modelli di Ollama
# (Hermes tiene ~22 GB sulla 3090 per 24 ore: ComfyUI finiva in "CUDA out of memory"). I modelli vengono solo
# scaricati dalla memoria, non cancellati: Ollama li ricarica da solo alla prossima domanda.
if ss -tln | awk '{print $4}' | grep -q ':8188$'; then
    echo "[errore] C'e' gia' un ComfyUI sulla porta 8188: usa quello, oppure fermalo (se e' di ai-tools:" >&2
    echo "         cd ~/ai-sessioni/ai-tools && ./start_ai_tools.sh comfy stop) e riprova." >&2
    exit 1
fi
for porta in 11499 11498 11435 11436; do      # ai-tools (3090, 4060), Orchestra (3090, 4060)
    for modello in $(curl -fsS -m 3 "http://127.0.0.1:$porta/api/ps" 2>/dev/null \
            | python3 -c 'import json,sys; [print(m["name"]) for m in json.load(sys.stdin).get("models", [])]' 2>/dev/null); do
        info "libero la GPU: scarico $modello dalla memoria (Ollama, porta $porta)"
        curl -fsS -m 120 "http://127.0.0.1:$porta/api/generate" -d "{\"model\":\"$modello\",\"keep_alive\":0}" >/dev/null \
            || echo "[warn] $modello non scaricato" >&2
    done
done
if [ -n "${CUDA_VISIBLE_DEVICES:-}" ]; then
    gpu="${CUDA_VISIBLE_DEVICES%%,*}"
    for _ in $(seq 30); do                    # la memoria si libera qualche secondo dopo lo scarico
        usati=$(nvidia-smi -i "$gpu" --query-gpu=memory.used --format=csv,noheader,nounits 2>/dev/null)
        [ "${usati:-0}" -le 1500 ] && break
        sleep 1
    done
    if [ "${usati:-0}" -gt 1500 ] && [ "${COMFY_FORZA:-0}" != 1 ]; then
        echo "[errore] La GPU di ComfyUI ha ancora ${usati} MiB occupati da:" >&2
        nvidia-smi -i "$gpu" --query-compute-apps=pid,process_name,used_memory --format=csv,noheader >&2
        echo "         Chiudi quel programma e riprova (COMFY_FORZA=1 per avviare lo stesso)." >&2
        exit 1
    fi
    echo "[ok] GPU di ComfyUI libera (${usati:-?} MiB in uso). Finche' ComfyUI lavora non scrivere a Hermes:"
    echo "     ricaricherebbe il suo modello sulla stessa GPU."
fi

cd ~/ai-sessioni/ComfyUI
source venv/bin/activate
export OLLAMA_HOST=http://host.docker.internal:11435
# shellcheck disable=SC2086
python main.py \
  --listen 0.0.0.0 \
  --port 8188 \
  --force-fp16 \
  --dont-upcast-attention \
  "${COMFY_MEM_ARGS[@]}" \
  --disable-cuda-malloc \
  --preview-method auto ${COMFY_EXTRA_ARGS:-}
