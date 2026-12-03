"""Test di video_loop.py (v1.0.0) e della rotta /video del manifold, senza ComfyUI ne' Ollama (chiamate simulate)."""
import json, os, sys, tempfile, threading, time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent; REPO = HERE.parent
sys.path.insert(0, str(HERE / "helpers")); sys.path.insert(0, str(REPO / "ollama" / "pipelines"))
from tiny import check, summary

import video_loop as V
salvati = set()
V.Pipeline._esiste = lambda self, cartella, nome: f"{cartella}/{nome}" in salvati

tmp = tempfile.mkdtemp()
V.STATO_FILE = os.path.join(tmp, "video_loop", "lavori.json")
V.LEZIONI_AGGIUNTE = os.path.join(tmp, "video_loop", "lezioni_aggiunte.md")
V.DIARIO = os.path.join(tmp, "video_loop", "diario.md")
V.ARCHIVIO = os.path.join(tmp, "video_loop", "archivio")

PIANO = {
    "titolo": "La mappa", "lingua_dialoghi": "it", "ambiente": "Night in a candle-lit tavern.",
    "personaggi": [{"nome": "the bald pirate", "aspetto": "a bald man with a grey beard", "voce": "a deep raspy pirate voice"},
                   {"nome": "the red-haired pirate", "aspetto": "a red-haired man with a scar", "voce": "a hoarse voice"}],
    "oggetti_fissi": ["a yellowed map with a red X"], "fotogramma": "Two men at a table.",
    "stile_visivo": "Modern drama shot on an ARRI Alexa, crisp digital image, no film grain.",
    "regole": ["Only these characters are in the room; nobody new enters, nobody is duplicated", "The keeper keeps walking while others speak"],
    "negativo": "robotic voice, duplicate person",
    "scene": [{"azione": "they study the map", "chi_parla": "", "battuta": ""},
              {"azione": "the keeper walks closer", "chi_parla": "the bald pirate", "battuta": 'Questa e\' la "volta" buona.'}],
    "musica": "suspenseful strings", "bpm": 85, "tonalita": "D minor",
}

# ── testi della scena ──────────────────────────────────────────────────────────────────────
stile = V.Pipeline._stile(PIANO)
check("stile: cinema digitale moderno (non pellicola anni '70)", "ARRI Alexa" in stile and "no film grain" in stile)
check("stile: personaggi fissi con nome, ripetuti in ogni clip", stile.count("The same character in every shot") == 2 and "the bald pirate: a bald man" in stile)
check("stile: regole della scena scelte dal piano", "nobody new enters, nobody is duplicated." in stile and "keeps walking while others speak." in stile)
check("stile: stile visivo scelto dal piano", stile.startswith("Modern drama shot on an ARRI Alexa"))
check("stile: senza stile nel piano si usa il cinema moderno", V.Pipeline._stile(dict(PIANO, stile_visivo="")).startswith(V.STILE_CINEMA))
check("stile: nel clip niente musica (traccia separata)", "no music. Scene:" in stile)
check("stile: oggetti fissi ripetuti in ogni clip", "The same object in every shot: a yellowed map" in stile)
check("stile: termina con 'Scene:' (ClipBattaglia aggiunge la scena)", stile.endswith("Scene:"))
cop = V.Pipeline._copione(PIANO)
righe = cop.splitlines()
check("copione: una riga 'NN | testo' per clip", len(righe) == 2 and righe[0].startswith("00 | ") and righe[1].startswith("01 | "))
check("copione: battuta nella lingua chiesta, tra virgolette", 'in Italian' in righe[1] and "\"Questa e' la 'volta' buona.\"" in righe[1])
check("copione: niente battuta dove nessuno parla", "says" not in righe[0])
check("copione: labbra sincronizzate, parla solo chi ha la battuta", "Only the bald pirate's lips move" in righe[1])
check("copione: voce del personaggio", "with a deep raspy pirate voice" in righe[1])

# ── piano: numero di clip forzato ──────────────────────────────────────────────────────────
p = V.Pipeline()
class R:
    def __init__(s, j): s._j = j; s.status_code = 200
    def json(s): return s._j
    def raise_for_status(s): pass
corto = dict(PIANO, scene=PIANO["scene"][:1])
p._lavoro = {"id": "Q", "richiesta": "r", "durata_s": None, "inizio": time.time(), "fase": "piano", "eventi": []}
with mock.patch.object(V.requests, "post", return_value=R({"message": {"content": json.dumps(corto)}})) as post:
    piano = p._piano("una scena", 3)
check("piano: scene allungate al numero di clip", len(piano["scene"]) == 3)
contenuto = post.call_args.kwargs["json"]["messages"][0]["content"]
check("piano: istruzioni per copiare le battute parola per parola", "VERBATIM" in contenuto)
check("piano: principio fisso su diritto d'autore e somiglianze", "COPYRIGHT AND LIKENESS" in contenuto and "never reference" in contenuto)
check("piano: le lezioni delle prove entrano nel prompt", "Armi ad avancarica" in contenuto and "ARRI Alexa" in contenuto)
lungo = dict(PIANO, scene=PIANO["scene"] * 9)
with mock.patch.object(V.requests, "post", return_value=R({"message": {"content": json.dumps(lungo)}})) as post:
    piano = p._piano("copione lungo", None)
check("piano senza durata: clip decisi dal copione, entro il massimo", len(piano["scene"]) == 18 and "between 1 and 24" in post.call_args.kwargs["json"]["messages"][0]["content"])
troppo = dict(PIANO, scene=PIANO["scene"] * 13)
with mock.patch.object(V.requests, "post", return_value=R({"message": {"content": json.dumps(troppo)}})):
    try:
        p._piano("copione troppo lungo", None); tagliato = True
    except ValueError as e:
        tagliato = "nessuna battuta viene tagliata" not in str(e)
check("copione oltre il limite: errore chiaro, nessuna battuta tagliata in silenzio", not tagliato)
check("piano: schema JSON e ragionamento spento", post.call_args.kwargs["json"]["format"] == V.SCHEMA_PIANO and post.call_args.kwargs["json"]["think"] is False)

# ── testo del fotogramma e controllo visivo ───────────────────────────────────────────────
testo_f = V.Pipeline._testo_fotogramma(dict(PIANO, fotogramma="Fixed tripod shot, medium plan. The keeper stands behind the counter. Two men sit at the table."))
check("fotogramma: niente frasi sull'inquadratura (Z-Image disegnava la cinepresa)", "tripod shot" not in testo_f and "behind the counter" in testo_f)
check("fotogramma: niente oggetti fissi che arrivano dopo", "red X" not in testo_f)
check("fotogramma: nessuno guarda l'osservatore, niente attrezzatura", "nobody looks at the viewer" in testo_f and "no cameras" in testo_f)
p.valves.ollama_url_aux = "http://aux"
class Img: content = b"png"
risposta_visione = R({"message": {"content": json.dumps({"modern_objects": ["zipper"], "film_equipment_visible": True, "people_looking_into_camera": 2})}})
with mock.patch.object(V.requests, "get", return_value=Img()), mock.patch.object(V.requests, "post", return_value=risposta_visione) as post_v:
    pr = p._controlla_fotogramma("video/X/partenza.png", PIANO)
check("visione: l'ambientazione viene dal piano (29/11: un taxi scartato a New York)", "candle-lit tavern" in post_v.call_args.kwargs["json"]["messages"][0]["content"])
check("visione: oggetti moderni, attrezzatura e sguardi diventano cose da evitare", pr == ["no zipper", "no film camera or tripod in the room", "nobody looks into the camera, everyone looks at what they are doing"])
p.valves.ollama_url_aux = ""
check("visione: senza Ollama aux il controllo non blocca", p._controlla_fotogramma("video/X/p.png", PIANO) == [])

# ── controlli oggettivi sul piano e correzione da parte del modello ───────────────────────
italiano = dict(PIANO, ambiente="Interno taverna di notte con la luce della luna", fotogramma="Due uomini al tavolo con una mappa",
                regole=["la mappa resta uguale"], personaggi=[{"nome": "oste", "aspetto": "uomo anziano con la barba", "voce": "roca"}],
                scene=[{"azione": "l'oste cammina verso il tavolo con le caraffe", "chi_parla": "oste",
                        "battuta": "Oste! Resta dietro al bancone e non fare scherzi. Se la rotta e' storta, la prossima caraffa te la versiamo noi… in testa."}])
pr = p._problemi(italiano)
check("problemi: descrizioni non in inglese", any("must be written in English" in x for x in pr))
check("problemi: battuta troppo lunga per un clip", any("Shot 0: the line has 23 words" in x for x in pr))
check("problemi: piano corretto senza problemi", p._problemi(PIANO) == [])
risposte = [italiano, italiano, italiano]
p._lavoro = {"id": "P", "richiesta": "r", "durata_s": None, "inizio": time.time(), "fase": "piano", "eventi": []}
with mock.patch.object(V.Pipeline, "_chiedi_piano", side_effect=lambda c: json.loads(json.dumps(risposte.pop(0)))) as chiedi:
    piano = p._piano("copione", None)
check("correzione: il piano torna al modello con i problemi (2 volte)", chiedi.call_count == 3 and "FIX THESE PROBLEMS" in chiedi.call_args.args[0])
check("ultima difesa: battuta divisa alla punteggiatura, parola per parola", len(piano["scene"]) >= 2
      and " ".join(sc["battuta"] for sc in piano["scene"]) == italiano["scene"][0]["battuta"]
      and all(len(sc["battuta"].split()) <= 13 for sc in piano["scene"]))
check("ultima difesa: stesso personaggio, azione che continua", all(sc["chi_parla"] == "oste" for sc in piano["scene"]) and "goes on speaking" in piano["scene"][1]["azione"])
risposte = [italiano, PIANO]
with mock.patch.object(V.Pipeline, "_chiedi_piano", side_effect=lambda c: json.loads(json.dumps(risposte.pop(0)))) as chiedi:
    piano = p._piano("copione", None)
check("correzione riuscita: si usa il piano corretto", chiedi.call_count == 2 and piano["ambiente"] == PIANO["ambiente"])

# ── template riempiti nel lavoro completo ──────────────────────────────────────────────────
grafi = []
def finto_esegui(self, grafo, timeout_s):
    grafi.append(json.loads(json.dumps(grafo)))
    if "10" in grafo and grafo["10"]["class_type"] == "SaveImage":
        return {"10": {"images": [{"subfolder": "video/X", "filename": "partenza_00001_.png"}]}}
    if "107" in grafo:
        return {"107": {"audio": [{"subfolder": "video/X", "filename": "musica_00001_.mp3"}]}}
    return {}
liberazioni = []
with mock.patch.object(V.Pipeline, "_piano", return_value=PIANO), \
     mock.patch.object(V.Pipeline, "_libera_llm", return_value=2), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: liberazioni.append(len(grafi))), \
     mock.patch.object(V.Pipeline, "_esegui", finto_esegui):
    p._lavoro = {"id": "X", "richiesta": "r", "durata_s": 10, "inizio": time.time(), "fase": "avvio", "eventi": []}
    p._lavora("una scena", 10)
check("lavoro: 6 grafi (fotogramma, scena, 2 ingrandimenti, musica, montaggio)", len(grafi) == 6, str(len(grafi)))
z, s, u, u2, m, mt = grafi
check("memoria: ComfyUI svuotato prima del piano e prima di OGNI clip da ingrandire (29/11: OOM al 15esimo clip del loop)", liberazioni[:3] == [0, 2, 3])
check("ingrandimento: una richiesta per clip, in ordine", (u["2"]["inputs"]["mode.start_iteration_index"], u["2"]["inputs"]["mode.max_iteration"]) == (0, 1)
      and (u2["2"]["inputs"]["mode.start_iteration_index"], u2["2"]["inputs"]["mode.max_iteration"]) == (1, 2))
check("ingrandimento: legge i clip 720p e salva i 1080p", u["1"]["inputs"]["cartella"] == "video/X/clip_720p" and u["10"]["inputs"]["filename_prefix"] == "video/X/clip_1080p/clip")
check("ingrandimento: frame di aggancio e audio del clip originale", u["3"]["class_type"] == "ClipBozza" and u["9"]["inputs"]["audio"] == ["4", 0])
check("fotogramma: Z-Image con stile moderno e aspetto dei personaggi", "ARRI Alexa" in z["5"]["inputs"]["text"] and "red-haired" in z["5"]["inputs"]["text"])
check("scena: negativo scelto dal piano aggiunto a quello base", s["85"]["inputs"]["value"].endswith(", robotic voice, duplicate person"))
check("scena: copione e stile inseriti", s["80"]["inputs"]["value"] == cop and s["81"]["inputs"]["value"] == stile)
check("scena: parte dal fotogramma in output/", s["56"]["inputs"]["image"] == "video/X/partenza_00001_.png [output]")
check("scena: un'iterazione per clip", s["68"]["inputs"]["mode.num_iterations"] == 2)
check("scena: clip nella cartella del lavoro", s["58"]["inputs"]["filename_prefix"] == "video/X/clip_720p/clip")
check("scena: audio del clip nel video, niente SeedVR2 nel loop LTX", s["57"]["inputs"]["audio"] == ["91", 0] and not any(n["class_type"].startswith("SeedVR2") for n in s.values()))
check("musica: volume udibile sotto le voci (-4 dB, rapporto 3)", mt["1"]["inputs"]["volume_musica_db"] == -4.0 and mt["1"]["inputs"]["abbassamento_sotto_voce"] == 3.0)
check("musica: strumentale, durata della scena, tonalita' del piano", "Instrumental only" in m["94"]["inputs"]["tags"] and m["98"]["inputs"]["seconds"] == 10.0 and m["94"]["inputs"]["keyscale"] == "D minor")
check("montaggio: clip 1080p + musica sotto i dialoghi", mt["1"]["inputs"]["cartella_clip"] == "video/X/clip_1080p" and mt["1"]["inputs"]["musica"] == "video/X/musica_00001_.mp3")
check("lavoro finito con il link al video", p._lavoro["fase"] == "finito" and p._lavoro["finale"] == "video/X/finale.mp4")
check("stato salvato su file", json.load(open(V.STATO_FILE))["fase"] == "finito")

# senza 1080p: i nodi SeedVR2 spariscono e il montaggio usa i clip 720p
grafi.clear(); p.valves.ingrandimento_1080p = False
with mock.patch.object(V.Pipeline, "_piano", return_value=PIANO), mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), mock.patch.object(V.Pipeline, "_esegui", finto_esegui):
    p._lavoro = {"id": "Y", "richiesta": "r", "durata_s": 10, "inizio": time.time(), "fase": "avvio", "eventi": []}
    p._lavora("una scena", 10)
check("senza 1080p: nessun passaggio SeedVR2", len(grafi) == 4 and not any("SeedVR2VideoUpscaler" in json.dumps(g) for g in grafi))
check("senza 1080p: montaggio sui clip 720p", grafi[3]["1"]["inputs"]["cartella_clip"] == "video/Y/clip_720p")
p.valves.ingrandimento_1080p = True

# copione con "nessuna colonna sonora": niente ACE-Step, montaggio con solo voci e ambiente
grafi.clear()
with mock.patch.object(V.Pipeline, "_piano", return_value=dict(PIANO, musica="")), mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), mock.patch.object(V.Pipeline, "_esegui", finto_esegui):
    p._lavoro = {"id": "N", "richiesta": "r", "durata_s": None, "inizio": time.time(), "fase": "avvio", "eventi": []}
    p._lavora("nessuna colonna sonora", None)
check("senza colonna sonora: niente ACE-Step", not any("TextEncodeAceStepAudio1.5" in json.dumps(g) for g in grafi))
check("senza colonna sonora: montaggio senza musica", grafi[-1]["1"]["inputs"]["musica"] == "" and p._lavoro["fase"] == "finito")
check("durata ricavata dal piano (2 clip = 10 s)", p._lavoro["durata_s"] == 10)

# ripresa: piano e fotogramma riusati, LTX dal primo clip mancante, 1080p solo i mancanti
grafi.clear()
salvati.update({"video/K/clip_720p/clip_00001_.mp4", "video/K/clip_1080p/clip_00001_.mp4"})
piano3 = dict(PIANO, scene=PIANO["scene"] + [{"azione": "they drink", "chi_parla": "", "battuta": ""}])
p._lavoro = {"id": "K", "richiesta": "r", "durata_s": 15, "inizio": time.time(), "fase": "errore", "eventi": [], "errore": "OOM",
             "piano": piano3, "fotogramma": "video/K/partenza_00001_.png"}
class SubitoThread:
    def __init__(s, target, args, daemon): s.t, s.a = target, args
    def start(s): s.t(*s.a)
with mock.patch.object(V.threading, "Thread", SubitoThread), mock.patch.object(V.Pipeline, "_piano") as piano_mock, \
     mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), \
     mock.patch.object(V.Pipeline, "_esegui", finto_esegui):
    r = p.pipe("riprendi", "video-loop", [], {})
check("riprendi: risposta e lavoro finito", "ripreso" in r and p._lavoro["fase"] == "finito" and "errore" not in p._lavoro)
check("riprendi: niente nuovo piano ne' nuovo fotogramma", not piano_mock.called and not any(g.get("10", {}).get("class_type") == "SaveImage" for g in grafi))
sc = grafi[0]
check("riprendi: LTX dal clip 2, dall'ultimo frame del clip 1, stessi seed", sc["68"]["inputs"]["mode"] == "For" and sc["68"]["inputs"]["mode.start_iteration_index"] == 1
      and sc["68"]["inputs"]["mode.max_iteration"] == 3 and sc["56"]["inputs"]["image"] == "video/K/clip_720p/ultimo_frame_00001_.png [output]")
ingr = [g for g in grafi if "SeedVR2VideoUpscaler" in json.dumps(g)]
check("riprendi: 1080p solo per i clip mancanti (2 e 3)", [g["2"]["inputs"]["mode.start_iteration_index"] for g in ingr] == [1, 2])
check("riprendi: nulla da riprendere se il lavoro e' finito", "Nessun lavoro da riprendere" in p.pipe("riprendi", "video-loop", [], {}))
check("archivio: lo stato di ogni lavoro resta salvato", os.path.exists(os.path.join(V.ARCHIVIO, "K.json")))
arch = json.load(open(os.path.join(V.ARCHIVIO, "K.json"))); arch.update(fase="errore", errore="OOM")
json.dump(arch, open(os.path.join(V.ARCHIVIO, "K.json"), "w"))
p._lavoro = {"id": "ALTRO", "richiesta": "r", "inizio": time.time(), "fase": "finito", "eventi": []}
grafi.clear()
with mock.patch.object(V.threading, "Thread", SubitoThread), mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), mock.patch.object(V.Pipeline, "_esegui", finto_esegui):
    r = p.pipe("riprendi K", "video-loop", [], {})
check("riprendi <id>: riprende un lavoro precedente dall'archivio", "ripreso" in r and p._lavoro["id"] == "K" and p._lavoro["fase"] == "finito")
check("riprendi <id>: lavoro inesistente", "non trovato" in p.pipe("riprendi NESSUNO", "video-loop", [], {}))

# annullato durante il piano: il thread si ferma senza mandare nulla a ComfyUI
grafi.clear()
def piano_poi_annullato(self, richiesta, n):
    self.pipe("annulla", "video-loop", [], {})   # l'utente annulla mentre il modello pianifica
    return PIANO
with mock.patch.object(V.Pipeline, "_piano", piano_poi_annullato), mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), mock.patch.object(V.Pipeline, "_esegui", finto_esegui), \
     mock.patch.object(V.requests, "post"):
    p._lavoro = {"id": "A", "richiesta": "r", "durata_s": None, "inizio": time.time(), "fase": "avvio", "eventi": []}
    p._lavora("scena", None)
check("annullato durante il piano: nessun fotogramma ne' clip", grafi == [] and p._lavoro["fase"] == "errore" and p._lavoro["errore"] == "annullato dall'utente")

# errore in una fase: il lavoro finisce in "errore" con il messaggio
def esegui_rotto(self, grafo, timeout_s): raise RuntimeError("ComfyUI: CUDA out of memory")
with mock.patch.object(V.Pipeline, "_piano", return_value=PIANO), mock.patch.object(V.Pipeline, "_libera_llm", return_value=0), \
     mock.patch.object(V.Pipeline, "_libera_comfy", lambda self: None), mock.patch.object(V.Pipeline, "_esegui", esegui_rotto):
    p._lavoro = {"id": "Z", "richiesta": "r", "durata_s": 10, "inizio": time.time(), "fase": "avvio", "eventi": []}
    p._lavora("una scena", 10)
check("errore: fase 'errore' e messaggio conservato", p._lavoro["fase"] == "errore" and "out of memory" in p._lavoro["errore"])

# ── riavvio di Pipelines con un lavoro a meta': non deve bloccare i nuovi ───────────────────
json.dump({"id": "R", "richiesta": "r", "inizio": time.time(), "fase": "clip", "eventi": []}, open(V.STATO_FILE, "w"))
check("riavvio: lavoro rimasto a meta' segnato come interrotto", V.Pipeline._carica_stato()["fase"] == "errore")

# ── comandi ────────────────────────────────────────────────────────────────────────────────
avviati = []
class FintoThread:
    def __init__(s, target, args, daemon): s.args = args
    def start(s): avviati.append(s.args)
p._lavoro = None
with mock.patch.object(V.threading, "Thread", FintoThread):
    risposta = p.pipe("20s due pirati in una locanda", "video-loop", [], {})
check("/video: risponde subito e avvia il lavoro in background", "avviata" in risposta and avviati == [("due pirati in una locanda", 20)])
p._lavoro = None
with mock.patch.object(V.threading, "Thread", FintoThread):
    p.pipe("copione con battute", "video-loop", [], {})
check("/video senza durata: la decide il piano", avviati[-1] == ("copione con battute", None))
with mock.patch.object(V.threading, "Thread", FintoThread):
    risposta2 = p.pipe("un'altra scena", "video-loop", [], {})
check("/video: un lavoro alla volta", "gia' una scena in lavorazione" in risposta2 and len(avviati) == 2)
p._lavoro = None
with mock.patch.object(V.threading, "Thread", FintoThread):
    p.pipe("999 scena lunghissima", "video-loop", [], {})
check("/video: durata limitata e multipla di 5 s", avviati[-1][1] == 120)
p._lavoro["fase"] = "clip"
with mock.patch.object(V.requests, "post") as post:
    r = p.pipe("annulla", "video-loop", [], {})
check("/video annulla: interrompe ComfyUI e svuota la coda", "annullato" in r and post.call_count == 2 and p._lavoro["fase"] == "errore")
p._lavoro = {"id": "W", "richiesta": "r", "durata_s": 10, "inizio": time.time(), "fase": "finito", "eventi": ["ok"], "finale": "video/W/finale.mp4"}
r = p.pipe("stato", "video-loop", [], {})
check("/video stato: link pubblico al video finito", "orchestra.tregambe.com/comfyui/view?filename=finale.mp4&subfolder=video%2FW&type=output" in r)

# ── lezioni aggiunte durante l'uso ────────────────────────────────────────────────────────
r = p.pipe("lezione nelle scene di notte niente lampade elettriche", "video-loop", [], {})
check("/video lezione: aggiunta e confermata", "Lezione aggiunta" in r and "lampade elettriche" in open(V.LEZIONI_AGGIUNTE).read())
check("/video lezione: i piani successivi la leggono", "lampade elettriche" in V.Pipeline._lezioni())
check("/video lezione senza testo: mostra le lezioni", "Lezioni per le scene video" in p.pipe("lezione", "video-loop", [], {}))
check("diario: ogni lavoro lascia il resoconto con le fasi", os.path.exists(V.DIARIO) and "Piano pronto" in open(V.DIARIO).read())

# ── template su disco coerenti con il codice ───────────────────────────────────────────────
scena = json.load(open(REPO / "ollama/pipelines/video_templates/scena_ltx.json"))
check("template scena: nodi usati dal codice presenti", all(k in scena for k in ("56", "57", "58", "68", "69", "79", "80", "81", "85", "90", "91")))
ingr = json.load(open(REPO / "ollama/pipelines/video_templates/ingrandimento_seedvr2.json"))
check("template ingrandimento: loop su tutti i clip della cartella", ingr["2"]["inputs"]["mode.max_iteration"] == ["1", 0])
import glob
for f in sorted(glob.glob(str(REPO / "ollama/pipelines/video_templates/*.json"))):
    testo = open(f).read(); grafo = json.loads(testo)
    pulito = "NaN" not in testo and all(set(n) <= {"class_type", "inputs", "_meta"} for n in grafo.values())
    try:
        json.dumps(grafo, allow_nan=False); valido = True
    except ValueError:
        valido = False
    check(f"template {os.path.basename(f)}: solo nodi API, JSON valido (29/11: NaN di ComfyUI nel template)", pulito and valido)
check("template scena: partenza da output/ (LoadImageOutput)", scena["56"]["class_type"] == "LoadImageOutput")
check("template scena: negativo generico (niente navi)", "ship" not in scena["85"]["inputs"]["value"])
mus = json.load(open(REPO / "ollama/pipelines/video_templates/musica_acestep.json"))
check("template musica: ACE-Step 1.5", mus["104"]["inputs"]["unet_name"] == "acestep_v1.5_turbo.safetensors")

# ── rotta /video del manifold ──────────────────────────────────────────────────────────────
import orchestra_manifold as M
man = M.Pipeline()
finto = mock.Mock(); finto.pipe.return_value = "ok-video"
with mock.patch.object(M.Pipeline, "_load_video_loop", return_value=finto):
    out = man.handle_video("/video 10s scena", "u1")
check("manifold: /video passa il testo a video_loop", out == "ok-video" and finto.pipe.call_args.kwargs["user_message"] == "10s scena")
with mock.patch.object(M.Pipeline, "_load_video_loop", return_value=finto):
    man.handle_video("/video", "u1")
check("manifold: /video senza testo = stato", finto.pipe.call_args.kwargs["user_message"] == "stato")

# ── rotta /regia del manifold ──────────────────────────────────────────────────────────────
finto_r = mock.Mock(); finto_r.pipe.return_value = "ok-regia"
with mock.patch.object(M.Pipeline, "_load_regia_loop", return_value=finto_r):
    out = man.handle_regia("/regia clip 1", "u1")
check("manifold: /regia passa il testo a regia_loop", out == "ok-regia" and finto_r.pipe.call_args.kwargs["user_message"] == "clip 1")
with mock.patch.object(M.Pipeline, "_load_regia_loop", return_value=finto_r):
    man.handle_regia("/regia", "u1")
check("manifold: /regia senza testo = stato", finto_r.pipe.call_args.kwargs["user_message"] == "stato")
with mock.patch.object(M.Pipeline, "_load_regia_loop", return_value=None):
    out = man.handle_regia("/regia stato", "u1")
check("manifold: /regia senza regia_loop.py = messaggio chiaro", "regia_loop.py non trovato" in out)

summary("VIDEO_LOOP")
