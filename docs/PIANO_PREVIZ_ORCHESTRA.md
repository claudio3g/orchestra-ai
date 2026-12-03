# Piano – Previz guidata come strumento standard di Orchestra (`/video`)

> **Stato del documento (3/12/2026): SUPERATO, non attuato.** Il 1/12 l'utente ha chiuso la regia con Orchestra e spostato il lavoro su ai-tools (Hermes). Piano e stato attuali: `ai-tools/docs/HANDOFF-ai-tools.md` sezione 22 (22.5 decisioni, 22.10 cose da fare).

Stato al 1/12/2026. Basato sulla prova in `ComfyUI/user/default/prove_blender_previz/` (risultati in `risultati.md`).
Nessuna modifica a `video_loop.py` finche' l'utente non approva.

## 1. Cosa e' gia' dimostrato (prova taverna, 3 clip da 5 s)

| Pezzo | Esito | Tempo |
|---|---|---|
| Previz Blender da script (stanza, mobili, 10 manichini animati, percorsi, sguardi, oggetti portati) | funziona, passate profondita'/posa/clay/luce | ~1,7 min per 15 s |
| Immagine iniziale Z-Image + Fun ControlNet Union (profondita' 0.8 + posa 0.6) | composizione identica alla previz su ogni seed | 12 s |
| Clip LTX-2.3 + IC-LoRA Union (profondita' 0.8), in catena | percorsi rispettati, un solo oste, oggetti portati e posati, voce e labiale intatti | ~2 min per clip |
| Punti deboli | identita' delle figure lontane (chi e' chi), davanti/dietro un ostacolo, coerenza dei volti tra inquadrature | – |

Regole di regia gia' ricavate (vanno in `lezioni.md` e nei controlli automatici, §4):
chi si muove e' grande nel primo fotogramma e non coperto da altri; varchi e passaggi larghi e ben visibili; testo
dell'immagine separato dal testo del video; niente frasi negative nel testo positivo ("nobody between them" crea
qualcuno); una sola persona per ruolo con un tratto unico (il grembiule) e nessun altro con quel tratto.

## 2. Le tre idee e come diventano strumenti

### Idea 1 – Fotogramma finale (keyframe) come guida
- **Cosa risolve:** derive alla fine dei clip (oste che resta davanti al bancone, oggetti spariti). LTX accetta guide a
  qualsiasi indice: `LTXVAddGuide` con `frame_idx = -1` (o 120) sull'immagine dello stato finale, insieme alla guida di
  profondita' gia' usata.
- **Come si ottiene l'immagine finale:** stesso metodo dell'immagine iniziale (ControlNet su profondita'/posa della
  previz al fotogramma finale). Rischio: volti/costumi diversi tra immagine iniziale e finale -> dipende dall'idea 2.
  Variante senza rischio d'identita': usare come "finale" un fotogramma gia' generato in cui lo stato e' giusto (es. il
  fotogramma 0 della scena per "oste dietro il bancone"), solo se il resto della scena e' uguale.
- **Provato il 1/12 (taverna v9): funziona.** Con il solo varco largo l'oste tornava davanti al bancone; con il
  fotogramma finale (`LTXVAddGuide` frame_idx -1, forza 1.0, insieme alla guida di profondita' 0.8) torna dietro il
  bancone girandoci attorno, senza costi di tempo. Immagine finale costruita senza nuovi modelli: ultimo fotogramma di
  un primo tentativo + la zona corretta presa dall'immagine iniziale (bordo sfumato). Automazione: le zone da
  sostituire si ricavano dai punti della posa della previz (riquadro del personaggio al fotogramma finale e al
  fotogramma 0), la zona sorgente e' l'immagine iniziale o un keyframe ControlNet.
- **Strumento:** `keyframe_guidati` – genera i fotogrammi chiave ai confini dei clip (0, 120, 240, 360) e LTX fa
  l'interpolazione con la guida di movimento. Nessun download.

### Idea 2 – Coerenza dei personaggi (scheda di riferimento)
- **Cosa risolve:** lo stesso personaggio uguale tra clip, tra inquadrature diverse e tra immagine iniziale e finale.
- **Opzione A (consigliata da provare per prima): IC-LoRA "Ingredients" di LTX-2.3** – 1,31 GB
  (`ltx-2.3-22b-ic-lora-ingredients-0.9.safetensors`, anche nella copia Comfy-Org). Una "scheda" (volto e figura di ogni
  personaggio, oggetti, ambiente su fondo nero) passata come video statico; prompt in due parti ("Reference sheet: ...
  Generated video: ..."). Incognite: risoluzione di addestramento 768x448, forza consigliata 1.0-1.4, compatibilita' con
  la guida di profondita' nella stessa generazione (non documentata), memoria (riferimento a piena risoluzione = token
  raddoppiati; con 32 GB di RAM siamo gia' a 2 GB liberi).
- **Provato il 1/12 (Opzione A):** nei primi piani e piani medi funziona bene (volti e costumi della scheda, stabili,
  voce intatta, ~2x il tempo: 205 s). Nel campo largo con figure piccole non tiene l'identita' (anche a forza 1.4, che
  in piu' sovrasta la guida e porta la RAM a 1,1 GB liberi). Uso consigliato: scheda per primi piani/piani medi;
  campo largo ancorato all'immagine iniziale. Per gli stessi volti in tutte le inquadrature manca l'anello "immagine
  iniziale del campo largo generata dalla scheda" -> Opzione B.
- **Opzione B:** un modello di modifica immagini (Flux Kontext / Qwen-Image-Edit) per generare le immagini iniziali e i
  keyframe di ogni inquadratura partendo dalla scheda. Pesi grandi (decine di GB), solo se A non basta.
- **Provato il 1/12 (Opzione B, Qwen-Image-Edit-2511 GGUF Q5, ~16,5 GB):** funziona come "scambio di persona" su
  un'immagine gia' composta (non come generazione da previz+scheda). Ogni personaggio si sostituisce partendo
  dall'immagine originale (le modifiche in catena degradano) e le zone si ricompongono con le maschere della previz.
  Con l'immagine ricomposta + guida di profondita' + scheda, l'oste resta quello della scheda per tutto il clip anche
  da vicino. Attenzione RAM: 1,6 GB liberi nel caso peggiore. Dettagli in `risultati.md`.
- **Strumento:** `scheda_personaggi` – dal piano (aspetto di ogni personaggio) Z-Image genera ritratto frontale, 3/4 e
  figura intera; si compone la scheda; si salva con il lavoro e si riusa in ogni clip/inquadratura e nelle versioni in
  altra lingua.

### Idea 3 – Piu' inquadrature dalla stessa previz
- **Cosa risolve:** regia da film (campo largo, primo piano di chi parla, controcampo) invece di una sola camera fissa,
  con posizioni, tempi e oggetti automaticamente coerenti perche' l'azione e' una sola.
- **Come:** la previz ha una lista di camere; per ogni inquadratura del piano si renderizzano le passate della camera
  scelta sull'intervallo di fotogrammi di quell'inquadratura. Il montaggio taglia tra camere seguendo la timeline
  comune. Il labiale resta buono perche' nei primi piani il volto e' grande.
- **Dipende dall'idea 2** (lo stesso volto visto da camere diverse) e richiede immagini iniziali per ogni camera.
- **Strumento:** `inquadrature` – piano di montaggio (camera, inizio, fine) e render multi-camera.

## 3. Architettura proposta (strumenti standard, usabili da Orchestra e poi da Hermes)

Il codice resta "meccanica"; regia, stile e regole restano nel piano e nelle lezioni (filosofia di `/video`).

```
copione --> [piano LLM + REGIA JSON] --> controlli --> [previz Blender] --> controlli automatici
        --> [scheda personaggi]* --> [keyframe ControlNet] --> controllo visivo (llava sui ritagli)
        --> [clip LTX + IC-LoRA (+ keyframe finali)] --> anteprima / [SeedVR2 1080p] --> [montaggio multi-camera]*
                                                                 (* = idee 2 e 3, dopo le prove)
```

1. **`regia` nel piano (estensione di `SCHEMA_PIANO`)** – oltre ai campi attuali, il modello di pianificazione compila
   una descrizione spaziale semplice, NON codice: stanza (misure), arredi da un catalogo fisso (bancone con apertura,
   tavolo, sgabello, camino, finestra, porta, scaffale, botte), personaggi (posizione, seduto/in piedi, colore di
   costume, tratto unico), azioni per inquadratura (percorso a tappe, posare/prendere oggetti, gesti, a chi guarda),
   camere. Validazione con schema JSON + controlli geometrici (§4); gli errori tornano al modello come oggi.
2. **`previz_da_piano.py`** – generalizzazione di `previz_locanda.py`: legge il JSON di regia, costruisce scena e
   animazioni con le funzioni gia' scritte (manichini, percorsi con passo continuo, sguardi, oggetti in mano), produce per
   ogni camera: profondita', posa, clay, luce, punti della posa, `scena.json`. Gira con `systemd-run` (MemoryMax) prima
   di ComfyUI. Velocita' del passo fissa (1,2 m/s): i tempi dei clip vengono dal percorso.
3. **Nodi/grafi ComfyUI nuovi in `video_templates/`**: `fotogramma_controlnet.json` (Z-Image + Fun ControlNet in
   catena), `scena_ltx_guidata.json` (come `scena_ltx.json` + LoRA + `GetICLoRAParameters` + `LTXVAddGuide` +
   `LTXVCropGuides`, guide di movimento e keyframe opzionali), stessi vincoli dei template attuali (solo
   class_type/inputs/_meta, test).
4. **`video_loop.py`** – nuova valvola `previz` (off = flusso attuale invariato); fasi nuove: regia -> previz ->
   keyframe -> clip guidati; ripresa (`/video riprendi`) anche dopo previz e keyframe; anteprima veloce.
5. **Comandi nel manifold**: `/video anteprima <copione>` = previz + clip "solo guida" a bassa risoluzione (~2 min per
   clip, nessuna ricerca di seed) per approvare la regia; `/video produci [id]` = keyframe ControlNet + clip guidati +
   SeedVR2. `/video regia [id]` mostra il foglio dei fotogrammi della previz.
6. **Hermes**: stessi comandi via API di Pipelines (gia' in lista).

## 4. Controlli automatici (le lezioni diventano codice oggettivo)

Nella previz (prima di usare la GPU per i modelli):
- ogni personaggio che si muove e' visibile nel fotogramma 0 per almeno N punti di posa e alto almeno ~60 px;
- nessun personaggio quasi nascosto nel fotogramma 0 (gia' implementato: avviso sotto 6 punti visibili);
- i percorsi non attraversano arredi (collisione 2D con le sagome dei mobili) e restano nell'inquadratura;
- varchi/passaggi larghi almeno 1,2 m e liberi in pianta; tratti chiave dei percorsi (girare attorno a un ostacolo)
  non coperti da altre figure nella vista della camera.
Sull'immagine iniziale/keyframe (llava sulla 4060, gia' usato da `/video`):
- ritaglio attorno al punto di partenza di ogni personaggio che si muove: "e' <descrizione del tratto unico>?";
- conteggio delle persone con il tratto unico (deve essere 1); se fallisce -> seed successivo (12 s a tentativo).

## 5. RAG e Qdrant di Orchestra: cosa possono dare (valutazione 1/12)

Stato attuale: Qdrant ha `orchestra` (327 pezzi di testo, nomic-embed-text-v1.5, 768 dim: script, knowledge, config;
157 pezzi sono pero' `routing_snapshots`, cioe' vettori numerici salvati come testo = rumore da togliere) e
`orchestra_routing` (50 frasi, MiniLM 384 dim, solo instradamento). Tutto testo, usato da `rag_filter.py` per la chat;
`/video` non usa il RAG: mette tutte le lezioni nel prompt del piano.

| Uso | Aiuta? | Come |
|---|---|---|
| Stesso aspetto/vestiti tra clip, scene, lingue | **in parte** | Il RAG garantisce lo stesso TESTO (descrizione canonica di volto, costume, voce, tratto unico, colore del manichino) e i riferimenti salvati (scheda, immagini approvate, seed). Il volto pero' lo tiene uguale solo il condizionamento dell'immagine (immagine iniziale/keyframe, Ingredients): il testo uguale non basta. |
| "Cast" tra produzioni (personaggi ricorrenti) | si' | Registro `personaggi` (file JSON = fonte di verita') + collezione `orchestra_cast` per trovarli per significato ("l'oste anziano" = "the innkeeper"). |
| Regia: set e blocking gia' riusciti | si' | Collezione `orchestra_regia`: set validati (taverna con bancone e varco), percorsi e camere che hanno funzionato; il pianificatore parte da un set provato invece di inventare la geometria. |
| Lezioni pertinenti | si', quando crescono | Recupero delle lezioni piu' vicine alla scena invece di metterle tutte nel prompt (oggi sono poche: non urgente). |
| Memoria di produzione | si' | Per ogni clip: previz, seed, forze, keyframe, esito e giudizio dell'utente -> "cosa ha funzionato per una figura lontana che torna dietro un ostacolo". |
| Controllo dell'identita' (il "secondo oste") | **si', con embedding di immagini** | Vettori dei volti/figure dei personaggi approvati; nei fotogrammi generati si confronta la persona nel riquadro previsto dalla previz con il riferimento. Serve un modello di embedding immagini (CLIP via fastembed, ~350 MB, o un modello per volti): download da approvare. Piu' affidabile di llava per "e' la stessa persona?". |

Proposta: (1) registro personaggi in JSON salvato con ogni lavoro e riusato da piano, testi e scheda (subito, nessun
download); (2) collezioni `orchestra_cast` e `orchestra_regia` con lo stesso embedding di testo gia' installato;
(3) dopo la prova Ingredients, embedding di immagini per il controllo d'identita'. Da fare a parte: togliere i
`routing_snapshots` dall'indice `orchestra`.

## 6. Blender dentro Orchestra, e Claude come regista

### 6.1 Come Orchestra comanda Blender
Orchestra gira nel container `ai-pipelines-session` (rete bridge, raggiunge ComfyUI sull'host a `172.19.0.1:8188`);
Blender e' lo snap dell'host e dal container non si puo' lanciare. Scelta: **Blender come nodo di ComfyUI**.
- Nodo `PrevizBlender` (pacchetto nodi versionato nel repo, collegato in `ComfyUI/custom_nodes/`): riceve il JSON di
  regia, lancia `systemd-run --user --scope -p MemoryMax=3G nice blender -b --factory-startup -P previz_da_piano.py`,
  restituisce i percorsi delle passate (profondita', posa, luce, punti) in `output/video/<lavoro>/previz/`.
- Vantaggi: un solo punto d'ingresso per `video_loop.py` (la stessa API `/prompt` di oggi), coda unica con i modelli
  (Blender non parte mentre LTX occupa la memoria), `/free` e `/interrupt` gia' gestiti, file serviti da `/view` (link
  pubblici e anteprime come oggi), ripresa dei lavori invariata.
- Alternative scartate: servizio HTTP separato per Blender (un altro demone da tenere vivo), "Blender MCP" interattivo
  (non riproducibile, serve l'interfaccia grafica).
- L'LLM di Orchestra NON scrive codice Blender: compila solo il JSON di regia (catalogo fisso di mobili e azioni);
  lo script e i controlli geometrici sono codice nostro, testato.

### 6.2 Ruoli
| Chi | Fa |
|---|---|
| Utente (produttore) | copione, scelte di gusto, approvazione finale |
| Orchestra (esecutore) | piano + regia JSON (qwen3.8:27b), previz, keyframe, clip, ingrandimento, montaggio, controlli automatici |
| Claude (regista/supervisore) | rivede regia e risultati a ogni tappa, corregge con comandi e lezioni, decide rifacimenti |

### 6.3 Cosa serve perche' Claude possa fare il regista
1. **Tappe con approvazione** (valvola `approvazione_regia`): il lavoro si ferma dopo (a) piano+regia, (b) previz,
   (c) keyframe, (d) anteprima clip; stato `in_attesa_regia` finche' arriva `/video approva` o una correzione.
2. **Fogli di controllo per ogni tappa**: foglio di fotogrammi della previz con i percorsi, immagine iniziale con i
   cerchi dei punti di partenza, fogli dei clip, trascrizione delle battute, esito dei controlli automatici.
3. **Stato leggibile da macchina**: `/video stato json` (fase, file, controlli, tempi) via API di Pipelines
   (Claude la usa gia' con il token locale, senza stamparlo).
4. **Comandi di correzione** (testo o JSON): `/video regia <modifica>` (es. "bancone: fine a x=-0.9", "oste: parte
   da 0.5,3.5"), `/video rifai clip 2 [forza 1.0] [finale]`, `/video seme 3 <n>`, `/video lezione <testo>` (gia' c'e').
5. **Memoria**: ogni correzione accettata diventa lezione o voce in `orchestra_regia` (§5), cosi' Orchestra sbaglia
   meno la volta dopo e la supervisione si riduce.
6. Come lavora Claude: l'utente apre una sessione e dice "segui il lavoro X"; Claude legge stato e fogli, corregge con
   i comandi, e alla fine riassume all'utente. Facoltativo: un controllo periodico mentre il lavoro avanza.

## 7. Ordine dei lavori proposto

| Passo | Contenuto | Download | Stima |
|---|---|---|---|
| 1 | ~~Correggere il ritorno e provare il keyframe finale (idea 1)~~ fatto il 1/12, funziona | no | – |
| 2 | `previz_da_piano.py` + schema `regia` + controlli geometrici, provati scrivendo a mano il JSON della taverna | no | mezza giornata |
| 3 | Il modello di pianificazione compila la `regia` da un copione (qwen3.8:27b), con correzioni | no | 2-3 h di prove |
| 4 | Nodo `PrevizBlender`, template ComfyUI, valvola `previz`, tappe con approvazione, `/video stato json` e comandi di regia in `video_loop.py` + test (con ok dell'utente) | no | 1 giorno |
| 5 | ~~Prova Ingredients (idea 2)~~ fatta il 1/12: si' per primi piani, no per figure piccole | 1,31 GB | – |
| 6 | Multi-camera e montaggio (idea 3) | no | mezza giornata |

Rischi: RAM (durante i clip guidati restano 2-3 GB liberi: tenere `/free` tra famiglie e nessun altro carico), la
qualita' della regia scritta dall'LLM (mitigata dal catalogo fisso e dai controlli), le figure lontane (mitigate dalle
regole di inquadratura e dal controllo llava), la potenza della 3090 (220 W sempre).
