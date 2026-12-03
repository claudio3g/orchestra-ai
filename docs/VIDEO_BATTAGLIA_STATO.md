# Video "battaglia navale" con ComfyUI – stato al 29/11/2026

> **Stato del documento (3/12/2026):** valido come riferimento del flusso HunyuanVideo del 29/11. Il seguito (casting a livelli, previz, confronto LTX/Hunyuan, licenze) e' nelle cose da fare di `ai-tools/docs/HANDOFF-ai-tools.md` (22.10).

Risultati completi e tabelle: `ComfyUI/output/video/battaglia/confronto_modelli.md`.
Script, prompt API e note delle prove: `ComfyUI/user/default/prove_battaglia/` (`risultati2.md`, `ram_zram.log`, griglie).

## Flusso migliore (workflow `battaglia_migliore`)

- HunyuanVideo 1.5 i2v 720p cfg-distilled fp8, **1024x768**, 24 fps, 121 frame per clip (5 s), 30 step, CFG 1,
  shift 7, **EasyCache soglia 0,1** (stesso dettaglio di "senza cache" in poco più di metà del tempo).
- Clip 1: i2v da un'immagine di partenza (configurazione provata) oppure, senza immagine, Hunyuan 720p t2v (CFG 6, ~36 min).
- Ogni clip parte dall'ultimo frame del precedente; il frame di aggancio viene scartato.
- **Encoder di testo sulla RTX 4060** (`SelectCLIPDevice` gpu:1), modello e VAE sulla **RTX 3090**.
- Passaggio finale per clip: `LiberaVRAM` → **SeedVR2 7B fp8** a 1440x1080 (VAE a tasselli 768, batch 21, sovrapposizione 3).
- Tempo misurato: ~22 min Hunyuan + ~5 min SeedVR2 per clip; 120 s ≈ 11 h.
- Stile con **tempi di ricarica storici** (un colpo per cannone, ricarica ~2 min; moschetti ~30 s) e **danni nel punto d'impatto**;
  verificato con il contatore di vampate `prove_battaglia/conta_vampate.py`.

## Avvio

1. `sudo nvidia-smi -i 1 -pl 220` (si azzera a ogni riavvio).
2. ComfyUI con entrambe le schede: `bash ComfyUI/user/default/prove_battaglia/avvia_comfy_2gpu.sh`
   (cuda:0 = 3090, cuda:1 = 4060; `--disable-cuda-malloc`, necessario anche per LTX GGUF).
3. Workflow `battaglia_migliore` nell'interfaccia, oppure `prove_battaglia/migliore_api.json` via API (`accoda.py`).
4. Video finale con audio: `bash ComfyUI/user/default/assembla_video_loop.sh output/video/battaglia/battaglia_migliore_1080p`.

## Componenti fuori da git

- Nodi `ComfyUI/custom_nodes/comfyui_battaglia/`: PianoBattaglia (modello, lunghezza clip e cicli secondo la VRAM),
  ClipBattaglia (scena per clip, varianti di seed), DecodificaVAEAdattiva (tasselli secondo la VRAM, riprova più piccoli),
  LiberaVRAM, BozzaBattaglia / ClipBozza / LatenteBozza (bozze).
- Nodi esterni installati il 29/11: `ComfyUI-SeedVR2_VideoUpscaler` (f736211), `ComfyUI-FlashVSR_Ultra_Fast` (4820b3f, con
  patch su `flash_attn`); backup e patch in `backup/comfyui_prima_upscaler_20261129_0506/`.
- Modelli in `/mnt/data/comfyui-models/` (Hunyuan 1.5, LTX-2.3, Wan 2.2, SeedVR2 7B, FlashVSR v1.1).

## Hardware: cose imparate

- La 3090 (eGPU Thunderbolt) è caduta dal bus 3 volte sotto carico prolungato (370 W, 280 W). Con **cavo da 0,5 m
  certificato e limite 220 W**: 2 h 26 di carico continuo stabile (53–55 °C, PCIe gen 4 x4).
- RAM: 32 GB + zram 7,8 GB (lz4) + swap 4 GB; l'OOM killer ha chiuso ComfyUI due volte (Wan 14B + Hunyuan in sequenza,
  FlashVSR su 15 s). Lavorare clip per clip e liberare la memoria tra modelli diversi.
- Scartati con prove: catena Hunyuan 480p → 720p → 1080p (meno realistica, 1080p troppo lento), 1104x832 e pesi fp16
  (più lenti, non più nitidi), bozza LTX rifinita da Hunyuan (eredita la composizione di LTX).

## Prossimi passi

- Ciclo lungo con il flusso migliore (proposta: prima 30 s = 6 clip, ~2 h 30).
- Integrazione in Orchestra (comando video nel manifold): vedi la proposta discussa in chat il 29/11.
