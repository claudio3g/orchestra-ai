# Handoff – Video con ComfyUI e Orchestra (`/video`) – stato al 1/12/2026

> **Stato del documento (3/12/2026): STORICO.** Vale per Orchestra `/video` e per il flusso battaglia fino al 1/12. Il lavoro video/regia continua con ai-tools (Hermes): documento vivo `ai-tools/docs/HANDOFF-ai-tools.md` sezione 22. Non aggiornare questo file.

Documento per chi riprende il progetto (persona o AI). Riassume cosa esiste, come si avvia, cosa e' stato provato, cosa
ha funzionato, cosa no e perche', e cosa resta da fare. Gli altri documenti di dettaglio sono indicati dove servono.

Documenti collegati:
- `docs/VIDEO_BATTAGLIA_STATO.md` – stato del flusso "battaglia navale" (29/11).
- `ComfyUI/output/video/battaglia/confronto_modelli.md` – TUTTE le tabelle delle prove (modelli, upscaler, ottimizzazioni).
- `ComfyUI/user/default/prove_battaglia/risultati2.md` – note grezze delle prove.
- `docs/PROMPT_PROVA_BLENDER_PREVIZ.md` – prompt per la prossima prova (guida da Blender).
- `ollama/pipelines/video_templates/lezioni.md` – la "memoria" di Orchestra per pianificare le scene.

---

## 1. Obiettivo e situazione in breve

L'utente vuole che **Orchestra** (Open WebUI + Pipelines + Ollama, su questo PC) produca **in autonomia** scene video
fotografiche "da film moderno" con dialoghi, labiale sincronizzato, suoni ed eventuale musica, partendo da un copione
in linguaggio naturale, usando **ComfyUI**. Il ruolo dell'assistente (Claude) e' supervisionare: correggere Orchestra,
insegnarle le lezioni, accorciare i tempi senza perdere qualita'. In futuro anche **Hermes** dovra' usare lo stesso
strumento (non ancora fatto).

Stato:
- Comando **`/video`** funzionante da Orchestra (manifold v3.10.0 + `video_loop.py` v1.0.0), sul branch git
  **`video-loop-v1`**, **NON ancora committato** (l'utente non ha chiesto il commit). Test: `tests/test_video_loop.py`
  88/88, manifold, image_loop, launcher, flag ComfyUI tutti verdi.
- Prima produzione completa da Orchestra: **"Due caraffe e una mappa bugiarda"** (taverna, 18 clip, 90 s, battute in
  italiano, nessuna musica). Interrotta il 29/11 dall'OOM killer al clip 15/18 dell'ingrandimento; ripresa il 1/12
  con `/video riprendi 20261129_172445_33ef` (vedi §9 per l'esito).
- Copione salvato in `ComfyUI/user/default/prove_battaglia/copioni/due_caraffe_e_una_mappa_bugiarda.txt`.
- L'utente vuole poi la **versione in inglese** della stessa scena.

---

## 2. Hardware e sistema (leggere prima di lanciare qualsiasi cosa)

| Componente | Dettaglio | Attenzione |
|---|---|---|
| GPU principale | **RTX 3090 24 GB, eGPU Thunderbolt** (PCI `3b:00.0`, UUID `GPU-ac65f775-…`, nvidia-smi index **1**, in ComfyUI **cuda:0**) | **E' caduta dal bus 3 volte** sotto carico prolungato (370 W e 280 W). Stabile con **cavo TB corto 0,5 m certificato + limite 220 W** (2 h 26 di carico continuo il 29/11, 53-55 °C, PCIe gen 4 x4). |
| GPU secondaria | RTX 4060 Laptop 8 GB (UUID `GPU-e0ef4f27-…`, index **0**, in ComfyUI **cuda:1 / gpu:1**) | Pilota anche lo schermo. Usata per encoder di testo (Hunyuan), Ollama aux (llava, llama3.2), FlashVSR in parallelo. |
| RAM | 32 GB + **zram 7,8 GB (lz4, prio 100)** + **swapfile 16 GB su `/mnt/data/swapfile` (prio 10, in fstab, nofail)** + `/swap.img` 4 GB (prio -1) | L'OOM killer ha chiuso ComfyUI/lo stack 4 volte (vedi §7). Lavorare **clip per clip** e svuotare ComfyUI tra famiglie di modelli. |
| Dischi | `/` Micron 1 TB (nvme0n1p5); `/mnt/data` Crucial P5 (nvme1n1p2, ext4, modelli) | Modelli in `/mnt/data/comfyui-models/` (cartelle `diffusion_models`, `text_encoders`, `vae` sono link). |

**Limite di potenza (si azzera a ogni riavvio, serve sudo, lo lancia l'utente):**
```bash
sudo nvidia-smi -i 1 -pl 220
```
Alternativa gia' prevista dal launcher: `ORCHESTRA_POWER_PROFILE=eco ORCHESTRA_POWER_MAIN_W=220` (richiede sudo NOPASSWD per
nvidia-smi, `document-ai/scripts/orchestra_power.sh`).

Diagnosi caduta 3090: `nvidia-smi` mostra solo la 4060 e `lspci -s 3b:00.0 -x` restituisce `ff ff ...`. Rimedio: spegnere
e riaccendere il box (o riavviare il PC con il box acceso). Non c'e' modo di recuperarla senza riavvio/riaccensione.

---

## 3. Avvio dello stack per i video

```bash
sudo nvidia-smi -i 1 -pl 220                      # utente
ORCHESTRA_COMFY_ROLE=dual bash start_ai_stack.sh  # ComfyUI vede 3090 (cuda:0) + 4060 (cuda:1)
```
- Il ruolo **`dual`** e' nuovo (`document-ai/scripts/orchestra_gpu_env.sh`, `comfyui_gpu_setup`): esporta
  `CUDA_VISIBLE_DEVICES=<main>,<aux>` e passa `--cuda-device all --disable-cuda-malloc` (il secondo e' obbligatorio per
  LTX-2.3 GGUF: senza, crash "CUDA error: invalid argument").
- Cambiando ruolo il launcher **ricrea** il container `ai-pipelines-session` (normale).
- Per lanciarlo senza terminale: `systemd-run --user --unit=orchestra-stack --setenv=ORCHESTRA_COMFY_ROLE=dual
  --working-directory=$HOME/ai-sessioni bash -c 'bash start_ai_stack.sh >> logs/orchestra_stack_video.log 2>&1'`
  (ComfyUI gira in primo piano dentro lo script: se l'OOM killer lo colpisce, cade l'unita' intera).
- Fuori dallo stack, per prove manuali: `ComfyUI/user/default/prove_battaglia/avvia_comfy_2gpu.sh`.
- Controlli rapidi: `nvidia-smi --query-gpu=index,name,power.limit --format=csv`, `swapon --show`,
  `docker ps`, `curl -s localhost:8188/queue`.

Inviare comandi a Orchestra senza la chat (come ha fatto l'assistente): API di Pipelines su `localhost:9099`,
`POST /v1/chat/completions`, `model: "orchestra_manifold.orchestra"`, header `Authorization: Bearer <token>` dal file
`~/ai-sessioni/.orchestra_token` (segreto locale: non stamparlo, non inviarlo fuori).

---

## 4. Orchestra: il comando `/video`

### 4.1 Comandi
| Comando | Effetto |
|---|---|
| `/video <copione o descrizione>` | avvia un lavoro in background; senza numero la durata la decide il piano dai dialoghi |
| `/video 20s <testo>` | durata fissa (multipli di 5 s, max `durata_max_s` = 120) |
| `/video stato` (o `/video`) | fase, clip pronti, ultimi eventi, link al fotogramma e al video finito |
| `/video annulla` | interrompe ComfyUI, svuota la coda; il thread si ferma alla fase successiva |
| `/video riprendi [id]` | riparte dall'ultimo punto completato (anche un lavoro vecchio, dall'archivio) |
| `/video lezione <testo>` | aggiunge una lezione che i piani successivi leggono; senza testo mostra le lezioni |

Un lavoro alla volta. Link al video: `https://orchestra.tregambe.com/comfyui/view?...` (Caddy) e percorso locale
`ComfyUI/output/video/<id>/finale.mp4`.

### 4.2 Flusso di un lavoro (`ollama/pipelines/video_loop.py`)
1. **Svuota ComfyUI** (`/free`) → **piano** con `qwen3.8:27b` (schema JSON): titolo, lingua dialoghi, stile visivo,
   ambiente, personaggi (nome, aspetto, voce), oggetti fissi, primo fotogramma, regole, negativo, scene da 5 s
   (azione, chi parla, battuta), musica (vuota = nessuna). Il prompt contiene un **principio fisso su diritto d'autore e
   somiglianze** e tutte le **lezioni** (`video_templates/lezioni.md` + `video_loop/lezioni_aggiunte.md`).
2. **Controlli oggettivi del piano** (`_problemi`): descrizioni in inglese, battute <= 13 parole per clip. I problemi
   tornano al modello che corregge (max 2 giri); poi le battute ancora lunghe si dividono alla punteggiatura, parola
   per parola, su clip consecutivi. Se le battute superano il limite di clip: errore esplicito (mai tagli silenziosi).
3. **Scarica gli LLM** dalla VRAM (keep_alive 0).
4. **Fotogramma** con Z-Image Turbo (`fotogramma_zimage.json`); testo = stile + ambiente + primo fotogramma (senza frasi
   su camera/treppiede) + aspetto dei personaggi + "no film crew, no cameras, no modern objects, nobody looks at the
   viewer". **Controllo visivo** con llava:7b su Ollama aux (4060): oggetti fuori epoca *rispetto all'ambientazione del
   piano*, attrezzatura da set, persone che guardano in camera → rigenerazione con "Avoid strictly: ..." (max 3).
5. **Clip LTX-2.3** (`scena_ltx.json`): loop ComfyUI, ogni clip 121 frame 1024x768 24 fps con **audio generato insieme**
   (voce, labiale, ambiente), parte dall'ultimo frame del precedente; prompt = stile (piano) + scena del clip
   (`ClipBattaglia`, seed = indice del clip). Salva `clip_720p/clip_*.mp4` (audio incluso) e `ultimo_frame_*.png`.
6. **Ingrandimento SeedVR2 7B a 1440x1080**: UNA richiesta per clip, ComfyUI svuotato prima di ognuna; il clip riceve il
   frame di aggancio del precedente (`ClipBozza`) e il suo audio (`AudioClip`). ~6 min per clip.
7. **Musica** ACE-Step 1.5 (solo se il piano la chiede), strumentale, durata della scena.
8. **Montaggio** (`MontaggioScena`, ffmpeg): concatena i clip; musica a -4 dB con ducking (sidechain, rapporto 3,
   soglia 0.08) sotto le voci. Uscita `finale.mp4`.
9. Stato in `video_loop/lavori.json` + `video_loop/archivio/<id>.json`; resoconto in `video_loop/diario.md`.

Valvole principali: `model_piano` (qwen3.8:27b), `parole_per_clip` 13, `correzioni_piano` 2, `model_visione` llava:7b,
`tentativi_fotogramma` 3, `secondi_per_clip` 5, `durata_max_s` 120, `ingrandimento_1080p` True, `volume_musica_db` -4,
`abbassamento_sotto_voce` 3, `timeout_piano_s` 600.

### 4.3 File
| File | Contenuto |
|---|---|
| `ollama/pipelines/video_loop.py` | pipeline (versionata sul branch) |
| `ollama/pipelines/video_templates/*.json` | grafi API ComfyUI: fotogramma, scena LTX, ingrandimento, musica, montaggio. **Solo** chiavi `class_type`/`inputs`/`_meta` (un NaN interno di ComfyUI aveva rotto l'invio, c'e' un test) |
| `ollama/pipelines/video_templates/lezioni.md` | lezioni versionate (immagine, persone, voci, fisica storica, diritto d'autore) |
| `ollama/pipelines/video_loop/` | runtime del container (proprieta' root): `lavori.json`, `archivio/`, `diario.md`, `lezioni_aggiunte.md` – **ignorati da git** (repo pubblico, contengono richieste utente) |
| `ollama/pipelines/orchestra_manifold.py` | rotta `/video` → `handle_video` (v3.10.0) |
| `tests/test_video_loop.py` | 88 controlli; aggiunto a `tests/run_all.sh`. Eseguire con un python che ha pydantic: `ComfyUI/venv/bin/python tests/test_video_loop.py` |

Dopo una modifica a `video_loop.py`: `docker restart ai-pipelines-session` (il manifold tiene in cache il modulo).

### 4.4 Filosofia (richiesta esplicita dell'utente)
Orchestra deve restare **flessibile** con copioni diversi: niente stile o regole di scena fissi nel codice. Il codice
contiene solo **meccanica** (catena dei clip, memoria, controlli oggettivi, montaggio). Stile, regole di continuita',
fisica e negativo li sceglie il piano, guidato dalle lezioni. Le correzioni dell'utente si insegnano con
`/video lezione` (non modificando il codice), le esperienze verificate vanno in `lezioni.md`.

---

## 5. ComfyUI: nodi, modelli, workflow

### 5.1 Nodi custom `ComfyUI/custom_nodes/comfyui_battaglia/` (fuori da git!)
| Nodo | Uso |
|---|---|
| `PianoBattaglia` | modello, lunghezza clip e numero di cicli secondo la VRAM utilizzabile (scala con l'area; `larghezza/altezza_finale` per le bozze; `modello_con_immagine` wan/hunyuan) |
| `ClipBattaglia` | prompt = stile + riga del copione "NN \| testo" in base al tempo del clip; seed = indice (+1000*variante, `varianti` "1:2,7:1") |
| `DecodificaVAEAdattiva` | decodifica a tasselli scelti dalla VRAM libera del device del VAE; su OOM libera e riprova con tasselli piu' piccoli |
| `LiberaVRAM` | scarica i modelli ComfyUI prima di nodi che gestiscono la memoria da soli (SeedVR2) |
| `BozzaBattaglia`, `ClipBozza`, `AudioClip`, `LatenteBozza` | leggono clip/audio/latenti salvati in `output/` (con controllo di percorso) |
| `MontaggioScena` | concat + musica con ducking via ffmpeg |
Patch e backup: `backup/comfyui_prima_upscaler_20261129_0506/` (custom_nodes tar, pip freeze prima/dopo, patch FlashVSR).

### 5.2 Nodi esterni installati il 29/11 (con conferma dell'utente)
- `ComfyUI-SeedVR2_VideoUpscaler` (numz, commit f736211) – modelli in `models/SEEDVR2` → `/mnt/data/.../upscaler_video/SEEDVR2` (7B fp8 + VAE).
- `ComfyUI-FlashVSR_Ultra_Fast` (lihaoyun6, 4820b3f) – **patch locale** in `src/models/wan_video_dit.py`: SeedVR2 registra
  un modulo `flash_attn` finto e FlashVSR lo credeva installato; ora controlla `flash_attn_func`. Modelli in `models/FlashVSR-v1.1`.
- 16 pacchetti pip aggiunti con vincoli (nessun pacchetto esistente aggiornato).

### 5.3 Modelli rilevanti (in `/mnt/data/comfyui-models/`)
LTX-2.3 22B distilled 1.1 Q5_K_M GGUF (+ Gemma 3 12B fp8, connectors, audio VAE, upscaler x2); HunyuanVideo 1.5 (720p i2v
fp8 e fp16, 720p t2v fp16, 480p t2v/i2v distillati, SR 720p e 1080p, upsampler latenti); Wan 2.2 (14B i2v/t2v fp8, 5B,
LoRA lightx2v); Z-Image Turbo; ACE-Step 1.5 (riscaricato il 29/11: era sparito dal disco); SeedVR2 7B fp8; FlashVSR v1.1.

### 5.4 Workflow UI salvati (`ComfyUI/user/default/workflows/`)
`battaglia_migliore` (Hunyuan i2v 1024x768 EasyCache 0.1, encoder testo su 4060, SeedVR2 1080p), `battaglia_unificato`,
`battaglia_bozza`, `battaglia_produzione`, i LOOP per modello e `Pirates!.json` (musica originale; l'utente ha creato
anche `Pirates20261130.json`). Gli script di costruzione stanno in `prove_battaglia/` (`build_*.py`).

---

## 6. Conoscenza raccolta (prove verificate)

### 6.1 Modelli video (dettagli in `confronto_modelli.md`)
- **LTX-2.3**: veloce (~1,7 min/clip 5 s), **unico con audio/voce/labiale nativi**; voce comprensibile in italiano,
  "leggermente elettronica"; immagine piu' morbida, risolta con SeedVR2. Usato da `/video`.
- **HunyuanVideo 1.5 i2v**: il piu' fotografico. Migliore configurazione (prove 29/11): 1024x768, 30 step,
  **EasyCache soglia 0.1** (dettaglio pari a "senza cache" in 57% del tempo), encoder testo sulla 4060; ~22 min/clip.
  Nessun audio. 1104x832 e pesi fp16: piu' lenti e non piu' nitidi.
- **Wan 2.2 14B**: fotografico solo partendo da un'immagine; da solo testo look da cartone; uomini in volo con CFG 1.
  E' il carico che faceva cadere la 3090.
- Catena Hunyuan 480p → SR 720p → SR 1080p: meno realistica, 1080p troppo lento (scartata). Bozza LTX rifinita da Hunyuan:
  eredita la composizione di LTX (scartata). Bozza 480p: troppo morbida per giudicare.

### 6.2 Upscaler (4 s di prova)
SeedVR2 7B: piu' fedele e pulito, ~6 min per clip 5 s a 1440x1080, 18 GB VRAM. FlashVSR: 3-4 volte piu' veloce, 6-9 GB
(sta sulla 4060), piu' nitido ma inventa dettagli. 4K da sorgente 720p = solo ingrandimento (non conviene).

### 6.3 Tempi misurati della produzione taverna (90 s, 18 clip)
piano 3-4 min (con 2 correzioni) · fotogramma con controllo visivo ~1 min · LTX 31 min · SeedVR2 ~108 min · montaggio
pochi secondi. **SeedVR2 e' il collo di bottiglia.**

### 6.4 Lezioni di regia (gia' in `lezioni.md`)
Camera fissa; personaggi/oggetti descritti uguali in ogni clip; nessuno entra/esce/si duplica (era comparso un secondo
oste); azioni che continuano durante le battute (oste fermo a meta' passo); sguardi naturali, mai in camera; luce
coerente (finestra con luce diurna di notte); stile "camera digitale moderna" (con "35mm" sembrava anni '70); mappa
aperta sul tavolo; abiti d'epoca espliciti (giubbotto da motociclista); primo fotogramma = stato iniziale del copione;
niente "pirate" nelle descrizioni (somiglianza con personaggi di un film famoso); armi ad avancarica: un colpo e lunga
ricarica; danni nel punto d'impatto; nessuno vola o sta in piedi in acqua.

---

## 7. Problemi incontrati e soluzioni (non ripeterli)

| Problema | Causa | Soluzione |
|---|---|---|
| 3090 caduta dal bus (3 volte) | carico lungo ad alta potenza su eGPU | cavo TB corto certificato + 220 W |
| OOM killer: Wan 14B poi Hunyuan | due famiglie di modelli in RAM | `/free` tra modelli |
| OOM: FlashVSR su 15 s a 1K | tutti i frame ingranditi in RAM | massimo 5 s per volta |
| OOM: LTX + SeedVR2 nello stesso loop | Gemma 12B + LTX + SeedVR2 > RAM | due passaggi separati |
| OOM: loop SeedVR2 di 18 clip (29/11 20:24) | ComfyUI cresce a ogni iterazione | una richiesta per clip con `/free` |
| Errore "Out of range float values" | template ricavato da un prompt eseguito con `is_changed: NaN` | template ripuliti + test |
| Piano 9B in italiano e battute da 21 parole | modello troppo piccolo | qwen3.8:27b + controlli + correzione |
| Piano 27B in timeout | Z-Image ancora in VRAM → LLM in parte su CPU | `/free` di ComfyUI prima del piano |
| 3 battute sparite | limite 60 s | limite 120 s + errore esplicito |
| Cinepresa su treppiede nel fotogramma | "fixed tripod shot" preso alla lettera | frasi di inquadratura tolte dal testo immagine + controllo visivo |
| Taxi scartato a New York | domanda di visione fissa sul '700 | ambientazione dal piano |
| `/video annulla` non fermava il piano | thread senza controllo | flag `annullato` controllato a ogni fase |
| Lavoro nuovo sovrascriveva il vecchio | un solo file di stato | `video_loop/archivio/<id>.json` |
| Musica non udibile | -16 dB + ducking 8 su una traccia gia' a -25 dB | -4 dB, rapporto 3, soglia 0.08 |
| `/tmp` svuotato al riavvio | script temporanei persi | tutto in `ComfyUI/user/default/prove_battaglia/` |
| LoadImage vuole un file esistente anche se non usato | validazione ComfyUI | immagine segnaposto in `input/` |
| Orari del diario un'ora indietro | container Pipelines in UTC | **da correggere** (TZ nel container) |

---

## 8. Cose da fare (in ordine di utilita')

1. **Verificare il video finale della taverna** (`ComfyUI/output/video/20261129_172445_33ef/finale.mp4`) con l'utente:
   labiale, voci, oste (cammina, non esce, non si duplica), mappa, sguardi, luce notturna.
2. **Versione inglese** della stessa scena (l'utente l'ha chiesta "una volta finito").
3. **Velocita' SeedVR2** senza perdere qualita': provare torch.compile (nodo `SeedVR2TorchCompileSettings`), SeedVR2 3B
   (download 3,4 GB: chiedere), oppure 1080p solo sulla ripresa approvata (prima anteprima 720p, 30 min).
4. **Prova Blender previz** (vedi `docs/PROMPT_PROVA_BLENDER_PREVIZ.md`).
5. **Hermes**: esporre `/video` come tool (stessa API di Pipelines o funzione dedicata).
6. Fuso orario del container Pipelines (TZ=Europe/Rome) e permessi della cartella `video_loop/` (root).
7. **Commit e PR** del branch `video-loop-v1` (solo su richiesta dell'utente; regole in `docs/VERSIONING.md`:
   branch, commit separati, PR, tag dopo `orchestra_smoke_test.sh --load`). Rigenerare i contesti AI
   (`document-ai/scripts/generate_ai_context.sh`). File da includere: `video_loop.py`, `video_templates/`,
   `orchestra_manifold.py`, `orchestra_gpu_env.sh`, `.gitignore`, `tests/test_video_loop.py`, `tests/run_all.sh`,
   `docs/*.md` di questo lavoro.
8. Salvare fuori da git (o in un repo privato) `custom_nodes/comfyui_battaglia` e `prove_battaglia/`: oggi li protegge
   solo il backup del 29/11.
9. Voci meno "elettroniche": provare indicazioni di voce piu' precise, oppure in futuro un TTS locale + lip sync.

---

## 9. Lavoro in corso al momento della stesura
`/video riprendi 20261129_172445_33ef` lanciato il 1/12 alle 08:11: piano, fotogramma e 18 clip 720p riusati,
ingrandimento dei clip 15-18 e montaggio (senza musica). Esito da verificare con `/video stato` o nel diario.

---

## 10. Preferenze dell'utente (vincolanti)
- Si lavora in **italiano**; l'utente decide, l'assistente propone e verifica.
- **Mai somiglianze con persone reali, attori o personaggi famosi; mai riferimenti a opere protette** (immagini, voci,
  musica). La musica si descrive con strumenti e atmosfera.
- Risultato **fotografico, realistico, da film moderno**, adatto a un 75": niente dettagli sgranati.
- **Prima i modelli gia' installati**; download grandi solo con ok esplicito (quando l'utente dice "scarica cio' che
  serve" vale per quel compito).
- Prove iniziali brevi (es. entro 30 min), poi cicli lunghi.
- **Backup prima di installare codice esterno**; l'installazione richiede conferma.
- Mai rischiare crash: controlli di memoria, ripresa dei lavori, limiti di potenza.
- Orchestra flessibile: insegnare con lezioni, non irrigidire il codice.
- Niente commit/push senza richiesta.
