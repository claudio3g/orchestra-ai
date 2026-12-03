# Prompt – Prova "previz stilizzata in Blender → video realistico guidato"

> **Stato del documento (3/12/2026): ESEGUITO il 1/12.** Prompt di partenza della prova previz; esiti e seguito in `ai-tools/docs/HANDOFF-ai-tools.md` sezione 22.

Da incollare in una nuova sessione (Claude Code nella cartella `~/ai-sessioni`). E' autosufficiente; il contesto
completo del progetto e' in `docs/HANDOFF_VIDEO_ORCHESTRA.md`, da leggere per primo.

---

## Prompt

Lavoriamo in italiano. Leggi prima `docs/HANDOFF_VIDEO_ORCHESTRA.md` (stato del progetto video, hardware, regole) e la
memoria `blender-sandbox-render`. Poi esegui una **prova di fattibilita'** di questa idea:

> Creare in Blender le azioni di una scena in forma **molto stilizzata** (manichini, oggetti semplici, camera fissa),
> e usare quel video come **guida di movimento/composizione** per generare la scena **realistica** con un modello
> video, indicando quale elemento stilizzato corrisponde a quale personaggio/oggetto.

### Perche' (problemi che deve risolvere)
Nella scena della taverna generata da Orchestra (`/video`, LTX-2.3 solo testo + immagine iniziale) i problemi erano
di **regia**, non di qualita' dell'immagine: l'oste fermo a meta' passo, un secondo oste diverso che entra, direzioni
dei movimenti incoerenti tra i clip, personaggi che guardano in camera invece che tra loro, mappa che cambia. La previz
dovrebbe fissare posizioni, percorsi, sguardi e oggetti; il modello deve "solo" renderli realistici.

### Scena di prova (UN clip, 5 s, poi eventualmente 3 clip consecutivi)
Taverna del '700 di notte, luce di candele, camera fissa all'altezza del tavolo. Due marinai originali seduti a un
tavolo con una mappa aperta e distesa (A: barbuto, robusto, sui 50 anni; B: magro, cicatrice sulla guancia, sui 30),
il tavolo da' le spalle all'ingresso; finestre con vetri dell'epoca, fuori buio. L'oste (sui 60, grembiule) cammina dal
bancone al tavolo con due caraffe, le posa e torna indietro. A guarda B mentre dice (in italiano, max ~13 parole):
"Questa e' la volta buona, la mappa e' autentica." B guarda la mappa, poi A.
Se serve un copione piu' ampio: `ComfyUI/user/default/prove_battaglia/copioni/due_caraffe_e_una_mappa_bugiarda.txt`.

### Cosa fare, a passi (fermati e mostrami il risultato a ogni passo)
1. **Ricognizione (senza installare nulla)**: verifica cosa offre gia' ComfyUI 0.39.2 installato. Nodi nativi presenti:
   `LTXVAddGuide`, `LTXVAddLatentGuide`, `LTXVCropGuides` (`comfy_extras/nodes_lt.py`), `WanVaceToVideo`
   (`comfy_extras/nodes_wan.py`). Mancano i **pesi**: IC-LoRA di LTX-2.3 per depth/pose/canny, oppure Wan 2.1/2.2 VACE,
   ed eventuali preprocessori (depth/pose) se non si renderizzano direttamente da Blender. Cerca sul web i nomi
   ufficiali, le dimensioni e la compatibilita' con **LTX-2.3 22B distilled GGUF Q5** (il modello che gia' usiamo, con
   audio). Presentami le opzioni con dimensioni dei download e **chiedimi l'ok prima di scaricare** (regola fissa).
   Preferenza: restare su LTX-2.3, perche' e' l'unico che genera insieme voce e labiale.
2. **Previz in Blender** (snap 5.3, `/snap/bin/blender`, render in background con il pattern della memoria:
   `systemd-run --user --scope -p MemoryMax=... nice -n 10 blender -b --factory-startup -P script.py`). Script Python
   in una cartella persistente nuova, es. `ComfyUI/user/default/prove_blender_previz/` (NON in `/tmp`: si svuota al
   riavvio). Manichini a capsule/blocchi con colori diversi per persona, tavolo, mappa (piano piatto), caraffe
   (cilindri), bancone, porta, finestra; camera fissa; 1024x768, 24 fps, 121 frame. Animazione: percorso dell'oste
   con passo continuo, teste orientate verso chi/cosa guardano. Esporta **tre passate**: render "clay" grezzo, mappa di
   **profondita'** normalizzata (Z pass / Mist) e, se serve, scheletri per la posa (o lascia che li estragga un
   preprocessore). Render Workbench/EEVEE: deve durare secondi, non minuti.
3. **Immagine iniziale**: genera il primo fotogramma realistico con Z-Image Turbo (come fa `/video`) partendo dalla
   profondita' del frame 0 della previz se possibile (controllo di composizione), altrimenti dal solo testo e verifica
   che la disposizione coincida.
4. **Generazione guidata**: LTX-2.3 con la guida (IC-LoRA depth/pose) + immagine iniziale + testo con le descrizioni
   fisse dei personaggi e la battuta. Prova 2-3 **forze della guida** (es. 0.5 / 0.75 / 1.0): troppo forte → sembra
   ancora un manichino; troppo debole → ignora i movimenti. Annota tempi e VRAM.
5. **Confronto** con il clip equivalente gia' generato senza guida (in `ComfyUI/output/video/20261129_172445_33ef/`):
   affianca i video (ffmpeg hstack), giudica: posizione e percorso dell'oste, sguardi, mappa uguale, nessuna persona in
   piu', labiale e voce ancora buoni, realismo. Estrai qualche fotogramma per l'analisi visiva.
6. **Rapporto**: tabella con tempi (previz, generazione), qualita', problemi; raccomandazione se e come integrarlo in
   Orchestra (es. `/video` che accetta una cartella di previz, oppure Orchestra che genera lo script Blender dal piano).
   Non modificare `video_loop.py` senza mio ok.

### Vincoli (obbligatori)
- **Nessuna somiglianza con persone reali, attori o personaggi famosi; nessun riferimento a film, brani, interpreti**
  (immagini, voci, musica). Non usare la parola "pirate" nelle descrizioni visive: usa "the bearded sailor", ecc.
- Risultato fotografico, da film moderno, adatto a un 75": nessun look anni '70, niente grana.
- **Prima la potenza della 3090: l'utente deve aver lanciato `sudo nvidia-smi -i 1 -pl 220`** (si azzera a ogni
  riavvio). Controlla con `nvidia-smi --query-gpu=index,name,power.limit --format=csv` (la 3090 e' index 1 per
  nvidia-smi ma cuda:0 in ComfyUI). Stack avviato con `ORCHESTRA_COMFY_ROLE=dual bash start_ai_stack.sh`.
- RAM 32 GB: mai due famiglie di modelli insieme; chiama `POST /free` di ComfyUI tra Z-Image, LTX e altro; Blender con
  `MemoryMax`. Se un lavoro `/video` di Orchestra e' in corso, **non** usare ComfyUI finche' non finisce (controlla
  `curl -s localhost:8188/queue` e `/video stato`).
- Modelli gia' installati per primi; ogni download o installazione di codice esterno solo dopo mio ok, con **backup**
  prima (come `backup/comfyui_prima_upscaler_20261129_0506/`: pip freeze + tar dei custom_nodes).
- Prove brevi prima (un clip, entro ~30 min), poi cicli lunghi.
- Repo pubblico: niente file con le mie richieste in git; nessun commit/push senza richiesta; branch + PR come da
  `docs/VERSIONING.md`.
- Non stampare mai il token di Orchestra (`~/ai-sessioni/.orchestra_token`).

### Criterio di successo
Il clip guidato mostra l'oste che cammina con passo continuo nel percorso previsto e torna indietro senza
sostituzioni, i due marinai si guardano/guardano la mappa come da previz, la mappa resta la stessa, nessuno guarda in
camera, labiale e voce restano al livello attuale, e il realismo non scende rispetto al clip senza guida. Se fallisce,
spiegare perche' e se un'altra strada (Wan VACE, solo profondita' sul primo frame, previz solo per i primi fotogrammi)
merita una seconda prova.

---

## Note per chi esegue (contesto tecnico gia' raccolto)
- Pro attesi: controllo diretto di blocking, sguardi, percorsi e continuita'; la stessa previz si riusa per piu'
  inquadrature e lingue (italiano/inglese).
- Contro attesi: tempo di preparazione in Blender (puo' generarlo Orchestra dal piano, ma va provato); taratura della
  forza della guida; il labiale continua a venire dal testo; nuovi pesi da scaricare e piu' memoria; HunyuanVideo 1.5
  (il piu' fotografico) non ha questo tipo di guida nel nostro setup.
- Tempi attuali di riferimento senza guida: LTX ~1,7 min per clip 5 s; SeedVR2 1080p ~6 min per clip.
- Esempi di script Blender gia' funzionanti su questo PC: `raccolta_ai_blender/galeone_sandbox/` (insidie di Blender
  5.x nella memoria `blender-sandbox-render`).
