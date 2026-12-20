# corto — cortometraggi a cartone animato in ComfyUI (tutto locale)

Le immagini di fino a tre personaggi + una storia scritta → un film di qualche scena, con musica e, se vuoi, personaggi che parlano.
Solo modelli locali; nessun servizio esterno, nessun LLM. Le voci (Qwen3-TTS) girano nel container `ai-tools-qwentts:1`
(`ai-tools/strumenti/qwentts`): nel venv di ComfyUI non si installa niente.

Pacchetto di nodi versionato nel repository e collegato in ComfyUI con un link simbolico:

```bash
ln -s ../../comfyui_nodes/corto ~/ai-sessioni/ComfyUI/custom_nodes/corto
```

## Come si usa

1. Avviare ComfyUI: `./start_ai_tools.sh comfy solo` (da `ai-tools`), oppure lo stack "ComfyUI da solo" dal pannello web.
   Serve il blocco di frequenza della 3090 (`sudo nvidia-smi -i <uuid 3090> -lgc 210,1650`), altrimenti il lanciatore rifiuta di partire.
2. Aprire `http://127.0.0.1:8188` → Workflow → **cortometraggio_cartone**.
3. Gruppo **0** (personaggi): fino a tre immagini, **P1** (protagonista, obbligatorio), **P2** e **P3**, ciascuna con il suo
   nome. Figura intera, sfondo semplice. Con il nome vuoto P2/P3 non si usano. Alias separati da virgola
   (`padroncina, bimba`): il primo va nel prompt, gli altri servono a riconoscerlo nella storia e nelle battute.
   Gruppo **1**: scrivere la storia (una scena per paragrafo, riga vuota tra le scene; righe con `#` = commenti)
   e scegliere il nome del `progetto`.
   **Chi è in scena**: per ogni scena *Corto: personaggi* passa a Qwen-Image-Edit solo le immagini dei personaggi
   nominati nel testo o che hanno battute (se nessuno, P1), e scrive nel prompt `Picture 1: Kiri. Picture 2: padroncina.`
   Per sceglierli a mano: `[Kiri, padroncina]` oppure `[P1,P3]` all'inizio del paragrafo.
   **Luogo** (1.3.0): `[Kiri, padroncina @ cucina]` (oppure solo `[@ cucina]`). Se esiste
   `ComfyUI/output/corto/<progetto>/luogo_cucina.png` (una tavola dell'ambiente, senza personaggi) e restano posti
   tra le 3 immagini di Qwen-Image-Edit, viene passata come ultima immagine con l'indicazione di usarla solo per
   il luogo. Senza tavola vale la descrizione scritta nel paragrafo.
4. **Scene parlate** (facoltative): nel paragrafo della scena, una riga per battuta che inizia con `>`:
   ```
   La bambina e' seduta nel letto, primo piano frontale, e parla a Kiri sorridendo.
   > bimba: Kiri! Ma sono le sette... Vuoi giocare con il mio guanto?
   ```
   Nel nodo *Corto: voci* una riga per voce, con lo stesso nome:
   - `bimba = corto_bimba_voce.wav | testo detto nel file`: clona un campione messo in `ComfyUI/input/`;
   - `bimba = A sweet 7-year-old girl's voice, ...`: crea una volta il campione `voce_bimba_campione.wav` dalla descrizione,
     poi ogni battuta clona quel campione, così la voce resta la stessa in tutto il film.
   Per le scene parlate conviene un'inquadratura ravvicinata e frontale di chi parla.
5. **Esegui**. Prima voci e fotogrammi chiave, poi i clip muti (Wan), poi quelli parlati (LTX), poi musica e montaggio.
6. Il film è in `ComfyUI/output/corto/<progetto>/film_NNN.mp4` (anteprima nel nodo finale).

**Rifare una scena**: in *Corto: storia → scene* mettere `scene_da_fare` = `3` (oppure `2,5`, `2-4`), cambiare `seme_base`
per avere una variante, Esegui. Il montaggio prende sempre il file più recente di ogni scena.
**Senza musica**: selezionare il gruppo 5 e Ctrl+B (bypass).
Una voce già fatta non si rifà finché non cambiano la battuta, la voce o il seme (firma in `voce_NNN.json`):
per rifarla basta cambiare il `seme` di *Corto: voci* o cancellare il `voce_NNN.wav`.

**Un personaggio nato in un fotogramma chiave** (es. la padroncina di Kiri) si trasforma in riferimento con Qwen-Image-Edit:
immagine = il fotogramma, prompt `Draw only the girl from picture 1 as a full-body character reference sheet ... plain white
background`, 832×1248, 8 passi; il risultato va in `ComfyUI/input/` e si carica come P2.

## Pipeline

| Fase | Modelli | Impostazioni |
|---|---|---|
| Fotogramma chiave (uno per scena) | Qwen-Image-Edit-2511 Q5_K_M GGUF, qwen_2.5_vl_7b_fp8, qwen_image_vae, LoRA Lightning 8 passi | 1–3 immagini di riferimento (i personaggi in scena, scalate come `FluxKontextImageScale`), bf16 (fp16 = immagine nera), AuraFlow shift 3.1, CFGNorm, cfg 1, euler/simple, 1280×720 |
| Animazione (un clip per scena) | Wan 2.2 14B i2v fp8 high/low, lightx2v 4 passi, umt5_xxl_fp8, wan_2.1_vae | shift 5, KSamplerAdvanced 0-2 / 2-4, cfg 1, 1024×576, 81 fotogrammi a 16 fps (5 s) |
| Musica (facoltativa) | ACE-Step 1.5 turbo | durata = durata del film |
| Voci (scene parlate) | Qwen3-TTS 12Hz 1.7B VoiceDesign / Base (clonazione), container `ai-tools-qwentts:1`, GPU 4060 | rete spenta, sola lettura; pesi in `models/tts` (secondo disco); 48 kHz stereo, 0,4 s tra le battute |
| Animazione delle scene parlate | LTX-2.3 22B distilled Q5_K_M GGUF, gemma 3 12B fp8, VAE video/audio, upscaler x2 | come la regia: 2 stadi (512×288 → 1024×576), 24 fps, fotogrammi = durata della voce (8k+1); voce codificata e tenuta fissa (`SetLatentNoiseMask` a 0): LTX muove solo le labbra |
| Montaggio | ffmpeg | ricodifica a 24 fps e alla dimensione del primo clip; traccia voci (silenzio nelle scene mute); musica abbassata sotto le voci (sidechain), allungata/tagliata alla durata del video, dissolvenza finale 2 s |

Le fasi girano in cicli nativi `StartLoop`/`EndLoop` (modo List): i modelli sono fuori dal ciclo e si caricano una volta sola.
I cicli B (Wan) e C (LTX) scorrono tutte le scene; `CortoClip` ha l'ingresso video "pigro" (lazy), quindi
per ogni scena viene calcolato solo il ramo giusto e i modelli dell'altro non si caricano.

## Nodi

| Nodo (`class_type`) | Ingressi | Uscite |
|---|---|---|
| `CortoStoria` | `storia`, `progetto`, `divisione` (paragrafi / ogni riga), `scene_da_fare`, `seme_base`, `fotogrammi`, `fps` | `scene` (lista), `numero_scene`, `durata_film_s` (le scene parlate sono stimate dal testo), `elenco` |
| `CortoVoci` | `scene`, `voci`, `gpu` (parte del nome, es. `4060`), `seme` | `scene` (le stesse), `rapporto`; scrive `voce_NNN.wav` |
| `CortoScena` | `scena` | `testo`, `numero`, `seme` (= seme_base + N), `prefisso_chiave`, `prefisso_clip`, `fotogrammi`, `fps`, `parlata` |
| `CortoParlato` | `scena` | `voce` (AUDIO lungo quanto il video), `fotogrammi`, `durata_s`, `testo` (scena + battute, per il prompt) |
| `CortoClip` | `scena`, `quali` (mute / parlate), `video` (lazy) | `numero`; salva `scena_NNN_xxxxx_.mp4` solo per le scene del tipo scelto |
| `CortoChiave` | `scena` | `immagine`: l'ultimo `chiave_NNN_*.png` della scena |
| `CortoPersonaggi` | `scena`, `istruzione`, `p1` + `nome_p1`, opz. `p2` + `nome_p2`, `p3` + `nome_p3` | `image1`–`image3` (solo i personaggi in scena, le altre vuote), `prompt` (`Picture N: nome` + istruzione + scena), `in_scena` |
| `CortoMontaggio` | `progetto`, `numero_scene`, opz. `attendi`, `musica`, `volume_musica` | `file_film`, `rapporto` |

## File prodotti

`output/corto/<progetto>/`: `chiave_NNN_*.png`, `voce_NNN.wav` (+ `.json` con la firma), `voce_<nome>_campione.wav`, `scena_NNN_*.mp4`, `film_NNN.mp4` (NNN = numero scena / numero del film).

## Rigenerare il workflow

```bash
cd ~/ai-sessioni/comfyui_nodes/corto
python3 crea_workflow.py                     # flusso generico (volpacchiotto); legge /object_info da 127.0.0.1:8188
python3 crea_workflow.py --variante kiri     # Kiri + padroncina parlante (storia in storia_kiri.txt), progetto kiri03
cp cortometraggio_cartone.json cortometraggio_cartone_kiri_parlato.json ~/ai-sessioni/ComfyUI/user/default/workflows/
```
Ogni comando scrive anche la versione API (`*_api.json`), utile per lanciare il flusso con `POST /prompt`.

## Versioni

- **1.3.0**: luogo della scena con `@ luogo` tra le parentesi quadre e tavola dell'ambiente facoltativa
  (`luogo_<nome>.png`); usato anche dal ponte `ai-tools/regia-codice/flusso/corto.py` (Hermes scrive `corto.json`,
  il regista riempie questo workflow e lo esegue).
- **1.2.0**: fino a 3 personaggi (P1–P3) con scelta automatica di chi è in scena; variante Kiri con la padroncina parlante.
- **1.1.0**: scene parlate (Qwen3-TTS nel container + labiale LTX-2.3), montaggio a 24 fps con voci e musica abbassata.
- **1.0.0**: storia → fotogrammi chiave (Qwen-Image-Edit) → clip (Wan 2.2) → musica (ACE-Step) → film.

Scrive `cortometraggio_cartone.json` (interfaccia) e `cortometraggio_cartone_api.json` (da inviare a `/prompt`).

## Tempi (RTX 3090 a 220 W)

Prova `volpe01` (3 scene da 5 s, musica): **16 min 30 s** in tutto per 15,2 s di film.
Fotogramma chiave ~50 s (il primo ~1 min 45 s con il caricamento di Qwen), clip ~4 min 20 s, musica + montaggio pochi secondi.
Regola pratica: ~5 min e mezzo per ogni scena da 5 s.
