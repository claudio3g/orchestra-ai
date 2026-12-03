# Regia con previz – conoscenza per Orchestra

> **Stato del documento (3/12/2026): NON PIU' MANTENUTO** (conoscenza per Orchestra `/regia`, abbandonata il 1/12). Lezioni aggiornate: `ai-tools/docs/HANDOFF-ai-tools.md` 22.6-22.7.

Esperienze verificate (prove del 1/12/2026 sulla scena della taverna). Valgono per ogni scena girata con la previz
Blender + guida di LTX-2.3. Gli strumenti di `regia_strumenti.py` applicano gia' le regole tecniche; queste note
servono a decidere COSA fare quando un controllo fallisce.

## Come funziona la catena
1. Previz (Blender): stanza, mobili, persone (manichini), percorsi, oggetti portati, punti di posa sul tavolo.
2. Immagine iniziale: Z-Image + ControlNet (profondita' e posa della previz). Decide CHI e' ogni figura e COME e' fatta
   ogni cosa (materiali, costumi). Tutto quello che e' sbagliato qui passa nel video.
3. Fotogramma finale: l'immagine iniziale con le zone degli oggetti ridisegnate nello stato finale (boccali posati).
   Nel clip vincola SOLO quelle zone (maschera): le persone restano libere di muoversi.
4. Clip LTX: guida di profondita' (movimenti), scheda dei personaggi (volti, costumi, oggetti), fotogramma finale.
5. Ingrandimento SeedVR2 a 1920x1080.

## Errori noti e rimedi
- **Oste davanti al bancone** nell'immagine iniziale (si vede l'orlo del grembiule o le gambe): il video lo fa
  partire dal punto sbagliato. Rimedio: un altro seed dell'immagine iniziale. Lo scambio di persona NON lo sposta.
- **Un'altra persona col grembiule** in sala: nel video diventa un secondo oste. Rimedio: un altro seed.
- **Un altro uomo vestito da oste** (camicia bianca e gilet, anche dietro il bancone): nel video e' LUI, o un terzo
  uomo, a portare i boccali e l'oste vero resta fermo (1/12: clip consegnato con un giovane bruno al posto dell'oste
  anziano). `nessun_altro_grembiule` ora include `vestiti_da_oste` = 1. Rimedio: un altro seed.
- **Camera che si muove** (l'inquadratura si stringe o cambia dopo il primo fotogramma, `camera_ferma` = false): la
  scena e' a camera fissa e il primo fotogramma deve restare l'inquadratura di tutto il clip. Rimedio: un altro seed
  del clip; se capita 2 volte di fila abbassa `forza_scheda` (0.6, poi 0.4): la scheda dei personaggi tende ad
  avvicinare la camera (1/12: clip consegnato largo al fotogramma 0 e stretto dal 20 in poi).
- **Oste sostituito nel clip**: `controlla_clip` -> `e_sempre_lo_stesso_oste` deve essere true (capelli grigi, non
  giovane, nel punto della previz ai fotogrammi 70 e 88). Se e' false con un'immagine iniziale giusta: un altro seed
  del clip; dopo 2 fallimenti un'altra immagine iniziale.
- **Boccali di vetro** in mano all'oste: nel video restano di vetro. Rimedio: un altro seed, oppure `aggiunta` con
  "the innkeeper's two tankards are opaque dull grey pewter, not glass".
- **Recipienti gia' sul tavolo dei marinai** nell'immagine iniziale: quando l'oste ci passa sopra diventano un terzo
  boccale. Rimedio: un altro seed. Non esiste uno strumento per cancellarli: il 1/12 una cancellazione su tutta la
  zona del tavolo ha distrutto mani, candela e mappa e il clip consegnato era da buttare.
- **Tavolo rovinato** (`tavolo_integro` = false: candela, mappa o mani dei marinai spariti, macchie): l'immagine non
  si usa, un altro seed.
- **Volti diversi dalla scheda**: `scambia_persona` (una persona per volta, sempre sull'immagine di partenza, mai
  sul risultato di un altro scambio).
- **Boccali che cambiano, si fondono o diventano tre nel clip**: rifare il fotogramma finale con un altro seed se il
  suo controllo non da' 2 recipienti di metallo; poi rigenerare il clip con un altro seed.
- Prima di consegnare ricontrolla con `controlla_tavolo` l'immagine iniziale usata: deve essere `tavolo_integro`.
- I controlli visivi sono di un modello piccolo: un singolo valore strano ("mixed") non basta a scartare; contano i
  campi booleani calcolati dagli strumenti (`dietro_il_bancone`, `nessun_altro_grembiule`, `mai_piu_di_due`,
  `due_alla_fine`).

## Procedura per correggere il clip 1 della taverna
1. Immagine iniziale: prova seed diversi con `fotogramma_iniziale` (12 s l'uno). Per ognuno `controlla_oste` e
   `controlla_tavolo`. Va bene se: `dietro_il_bancone` = true, `nessun_altro_grembiule` = true,
   `material_of_objects_in_hands` = "metal", `vessels_on_table` = 0, `tavolo_integro` = true. Al massimo 15 seed; se nessuno va bene del
   tutto, scegli quello con oste dietro il bancone, nessun altro grembiule e tavolo vuoto, e usa `aggiunta` per il
   materiale dei boccali.
2. `fotogramma_finale` sull'immagine scelta: deve risultare `vessels_on_table` = 2 e materiale metal (altrimenti
   un altro seed, max 4).
3. `genera_clip` (4 min) e `controlla_clip`: servono `mai_piu_di_due` = true, `due_alla_fine` = true, 0 recipienti
   nei fotogrammi 0 e 70, `oste_al_primo_fotogramma.dietro_il_bancone` = true, `e_sempre_lo_stesso_oste` = true e
   `camera_ferma` = true.
   `tavolo_integro_alla_fine` e' indicativo (le braccia dell'oste coprono le mani): non scartare solo per quello. Se fallisce: un altro seed del clip
   (max 3), poi torna al punto 1 con un'altra immagine.
4. `ingrandisci` il clip approvato, poi `consegna` con un rapporto breve: cosa hai controllato, quanti tentativi,
   cosa resta imperfetto.

## Regole per nuove scene
- Chi si muove deve essere grande e ben visibile nel primo fotogramma, mai coperto da altri.
- Ogni oggetto portato ha un punto di posa libero nell'inquadratura (non dietro mani, candele, altri oggetti).
- Al massimo un oggetto per mano; oggetti vicini si fondono.
- Testo dell'immagine iniziale e testo del video sono diversi: nell'immagine niente azioni o gruppi rumorosi.
- Niente frasi negative nel testo positivo ("nobody between them" fa comparire qualcuno).
