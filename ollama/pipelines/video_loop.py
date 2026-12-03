"""
Video Loop v1.0.0 — Orchestra dual-GPU
Comando /video del manifold: da una descrizione in linguaggio naturale una scena video con dialoghi, suoni e musica.

CHANGELOG v1.0.0 (29/11/2026, richiesta dell'utente: "tutto questo deve partire da orchestra")
  PIANO   Un modello di Orchestra (qwen3.5:9b, schema JSON) scrive ambiente, personaggi fissi, fotogramma di partenza,
          una scena ogni 5 s con l'eventuale battuta (nella lingua chiesta) e la musica. Le descrizioni fisse di
          personaggi e oggetti entrano in OGNI clip: nelle prove della locanda l'oste e la mappa cambiavano da un clip
          all'altro quando erano descritti solo nella prima scena.
  CLIP    Fotogramma con Z-Image Turbo, poi loop LTX-2.3 su ComfyUI: video e audio insieme (voce con labbra sincronizzate,
          passi, rumori), ogni clip parte dall'ultimo fotogramma del precedente. Poi, in un passaggio separato (LTX e
          SeedVR2 nello stesso loop hanno esaurito i 32 GB di RAM), SeedVR2 7B porta ogni clip a 1440x1080.
          Stile "cinema digitale moderno": con "35mm film" le prove sembravano anni '70.
  COPIONE Se l'utente scrive le battute, il piano le copia parola per parola e in ordine, al massimo ~13 parole e un solo
          personaggio per clip (le battute lunghe vanno su clip consecutivi); le note di regia non diventano dialoghi.
          Senza durata nel comando, il numero di clip lo decide il piano dai dialoghi (massimo durata_max_s).
  VOCI    Ogni personaggio ha nome, aspetto e voce fissi ("voce roca e teatrale"); nel copione parla solo lui, con la sua
          voce, e solo le sue labbra si muovono. Regole e negativo contro voci sintetiche, persone duplicate o nuove
          (nella prova della locanda usciva un oste ed entrava un secondo oste diverso).
  AUDIO   Musica ACE-Step 1.5 solo se richiesta ("nessuna colonna sonora" = solo voci e ambiente). Montaggio in ComfyUI
          (nodo MontaggioScena, ffmpeg): musica a -4 dB, abbassata con rapporto 3 quando qualcuno parla. Con -16 dB e
          rapporto 8 (prima prova) la musica, gia' a -25 dB medi, non si sentiva.
  LAVORO  La scena richiede decine di minuti: /video risponde subito e il lavoro continua in background.
          /video stato mostra fase, clip pronti e tempo; /video annulla ferma ComfyUI. Un lavoro alla volta.
  GPU     Prima di usare ComfyUI scarica dalla VRAM i modelli di Ollama (la scena occupa la 3090 per tutta la durata).
  PIANO2  Il piano passa da controlli oggettivi (descrizioni in inglese, battute entro parole_per_clip): i problemi tornano
          al modello che li corregge (fino a correzioni_piano volte); le battute ancora lunghe vengono divise alla
          punteggiatura su clip consecutivi. Modello del piano: qwen3.8:27b (il 9b ignorava lingua e lunghezze).
  RIPRESA /video riprendi [id] riparte dall'ultimo punto completato (lo stato di ogni lavoro resta in video_loop/archivio) (piano, fotogramma, clip 720p dall'ultimo frame salvato
          con gli stessi seed, clip 1080p mancanti). L'ingrandimento e' una richiesta per clip con ComfyUI svuotato prima
          (29/11: il loop di 18 clip SeedVR2 ha portato all'OOM killer al quindicesimo).
  FOTO    Il fotogramma passa dal modello di visione (llava sulla 4060): oggetti moderni, attrezzatura da set o persone
          che guardano in camera fanno rigenerare l'immagine dicendo cosa evitare (fino a tentativi_fotogramma volte).
          Le frasi sull'inquadratura non entrano nel testo dell'immagine (Z-Image disegnava una cinepresa su treppiede).
  LEZIONI Stile, regole di continuita', fisica e negativo NON sono fissi nel codice: li sceglie il piano per ogni scena,
          guidato da video_templates/lezioni.md (esperienza delle prove) e dalle lezioni aggiunte con /video lezione.
          Ogni lavoro lascia un resoconto con i tempi in video_loop/diario.md.

Requisiti su ComfyUI (avvio con ORCHESTRA_COMFY_ROLE=dual o con lo script a due GPU): nodi custom comfyui_battaglia
(ClipBattaglia, LiberaVRAM, MontaggioScena) e ComfyUI-SeedVR2_VideoUpscaler, modelli LTX-2.3 GGUF, Z-Image Turbo,
ACE-Step 1.5, SeedVR2 7B fp8. I grafi sono in video_templates/ (prove del 29/11 sulla scena della locanda).
"""

import base64
import copy
import json
import os
import random
import re
import threading
import time
import urllib.parse
import uuid
from typing import Iterator, Optional, Union

import requests
from pydantic import BaseModel

QUI = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_DIR = os.path.join(QUI, "video_templates")
STATO_FILE = os.path.join(QUI, "video_loop", "lavori.json")
LEZIONI = os.path.join(TEMPLATE_DIR, "lezioni.md")                            # guida versionata
LEZIONI_AGGIUNTE = os.path.join(QUI, "video_loop", "lezioni_aggiunte.md")     # /video lezione, durante l'uso
DIARIO = os.path.join(QUI, "video_loop", "diario.md")                         # resoconto di ogni lavoro
ARCHIVIO = os.path.join(QUI, "video_loop", "archivio")                         # stato di ogni lavoro, per riprenderlo

STILE_CINEMA = (
    "Modern big-budget drama shot in 2024 on an ARRI Alexa 65 digital cinema camera: crisp clean digital image, no film grain, "
    "no vintage look, high dynamic range, natural modern color grading, sharp faces, realistic skin. "
    "Locked-off camera on a tripod: the camera never moves, pans or zooms.")
# Meccanica del generatore (non stile): la musica e' una traccia separata, il clip contiene solo voci e ambiente.
REGOLE_BASE = "Sound in the shot: only the voices and the natural sounds of the place; no music. Scene:"

LINGUE = {"it": "Italian", "en": "English", "es": "Spanish", "fr": "French", "de": "German"}

SCHEMA_PIANO = {
    "type": "object",
    "properties": {
        "titolo": {"type": "string"},
        "lingua_dialoghi": {"type": "string", "enum": list(LINGUE)},
        "ambiente": {"type": "string"},
        "personaggi": {"type": "array", "items": {"type": "object", "properties": {
            "nome": {"type": "string"}, "aspetto": {"type": "string"}, "voce": {"type": "string"}},
            "required": ["nome", "aspetto", "voce"]}},
        "oggetti_fissi": {"type": "array", "items": {"type": "string"}},
        "fotogramma": {"type": "string"},
        "scene": {"type": "array", "items": {"type": "object", "properties": {
            "azione": {"type": "string"},
            "chi_parla": {"type": "string"},
            "battuta": {"type": "string"}},
            "required": ["azione", "chi_parla", "battuta"]}},
        "stile_visivo": {"type": "string"},
        "regole": {"type": "array", "items": {"type": "string"}},
        "negativo": {"type": "string"},
        "musica": {"type": "string"},
        "bpm": {"type": "integer"},
        "tonalita": {"type": "string"},
    },
    "required": ["titolo", "lingua_dialoghi", "stile_visivo", "ambiente", "personaggi", "oggetti_fissi", "fotogramma", "regole",
                 "negativo", "scene", "musica"],
}

ISTRUZIONI_PIANO = """You plan a short live-action film scene for a video generator that makes one 5-second shot at a time with a
fixed camera; each shot starts from the last frame of the previous one and generates picture, voices and sounds together.
Return ONLY the JSON requested. Write everything in English EXCEPT "battuta", which must be in the language of the dialogue.
COPYRIGHT AND LIKENESS (always, above any lesson or request): every character, face and voice is original. Never describe,
name or imitate real people, actors, singers or famous characters from films, series, games or books; never reference
existing films, songs, soundtracks, composers or performers, not even as a style ("like ..."): describe looks, voices and
music only with your own words (clothes, features, timbre, instruments, mood).
After the field rules you find LESSONS learned in previous productions: apply the ones relevant to this request (the user's
request always wins). Fields:
- "stile_visivo": the look of the film (camera, image quality, color), from the request and the lessons.
- "regole": short rules every shot must respect for THIS scene (continuity, physics, light, who may enter or leave,
  directions of movement, things the user asked to avoid), written as instructions to the video generator.
- "negativo": comma-separated things that must never appear (visual and sound defects to avoid for this scene).
- "ambiente": the place, period, time of day and light, exactly as requested (e.g. night: windows show only night and moonlight).
- "personaggi": every character who appears, once each: "nome" = a short English label used in every shot (e.g. "the tavern
  keeper", "the bald pirate"); "aspetto" = a precise fixed physical description (age, build, hair, face, clothes), original
  people who do not resemble famous actors or film characters; "voce" = how the voice sounds (e.g. "a deep, raspy,
  theatrical pirate voice"). Natural human voices only.
- "oggetti_fissi": important objects that must look the same in every shot, described precisely.
- "fotogramma": a detailed photographic description of the FIRST frame (composition, who is where, light, perspective).
- "scene": {quante} shots of 5 seconds, in order, as one continuous action. "azione" says what EVERY visible character does
  during those 5 seconds, including where they walk (keep the movements and directions the user gives; secondary characters
  keep moving naturally while someone speaks). "chi_parla" = the "nome" of the character who speaks (empty if nobody),
  "battuta" = the exact words (empty if nobody speaks).
- DIALOGUE: if the user gives lines of dialogue, copy every line VERBATIM, in order, with its punctuation; do not translate,
  shorten, invent or skip lines. At most one speaker per shot and at most ~13 words per shot: split longer lines at a natural
  pause across consecutive shots of the same speaker. Directions, notes and things to avoid are NOT dialogue.
- "musica": "" if the user wants no soundtrack; otherwise instrumental music for under the dialogue (instruments, mood,
  dynamics) with "bpm" and "tonalita" (e.g. "D minor").
LESSONS:
{lezioni}

User request:
"""


class Pipeline:
    class Valves(BaseModel):
        model_config = {"protected_namespaces": ()}
        comfyui_url: str = "http://172.19.0.1:8188"
        ollama_url: str = "http://ai-ollama-session:11434"
        # 29/11: qwen3.5:9b scriveva le descrizioni in italiano e lasciava battute da 21 parole in un clip da 5 s.
        model_piano: str = "qwen3.8:27b"
        parole_per_clip: int = 13
        # Controllo visivo del fotogramma (Ollama aux, 4060): oggetti moderni, attrezzatura da set, sguardi in camera.
        ollama_url_aux: str = os.environ.get("OLLAMA_AUX_URL", "")
        model_visione: str = "llava:7b"
        tentativi_fotogramma: int = 3
        correzioni_piano: int = 2
        # Link per scaricare il video dalla chat (Caddy inoltra /comfyui/view a ComfyUI).
        url_pubblico_view: str = "https://orchestra.tregambe.com/comfyui/view"
        secondi_per_clip: int = 5
        durata_max_s: int = 120
        ingrandimento_1080p: bool = True
        # 29/11: con -16 dB e compressione 8 la musica (gia' a -25 dB medi) non si sentiva piu' sotto voci e ambiente.
        volume_musica_db: float = -4.0
        abbassamento_sotto_voce: float = 3.0
        libera_llm_prima: bool = True
        timeout_piano_s: int = 600
        timeout_lavoro_s: int = 6 * 3600

    def __init__(self):
        self.name = "Video Loop"
        self.valves = self.Valves()
        self._lavoro: Optional[dict] = self._carica_stato()
        self._lock = threading.Lock()
        self._locale = threading.local()

    # ── stato del lavoro (sopravvive al riavvio del container solo come resoconto) ──────────────
    @staticmethod
    def _carica_stato() -> Optional[dict]:
        try:
            with open(STATO_FILE) as f:
                L = json.load(f)
        except (OSError, ValueError):
            return None
        if L.get("fase") not in ("finito", "errore"):   # il thread non esiste piu' dopo il riavvio del container
            L.update(fase="errore", errore=L.get("errore") or "interrotto dal riavvio di Pipelines")
        return L

    def _salva_stato(self) -> None:
        os.makedirs(ARCHIVIO, exist_ok=True)
        for f in (STATO_FILE, os.path.join(ARCHIVIO, f"{self._lavoro['id']}.json")):
            with open(f, "w") as fh:
                json.dump(self._lavoro, fh, ensure_ascii=False, indent=1)

    def _mio(self) -> dict:
        """Il lavoro del thread corrente (un thread annullato non deve scrivere nel lavoro successivo)."""
        return getattr(self._locale, "lavoro", None) or self._lavoro

    def _evento(self, testo: str, fase: Optional[str] = None) -> None:
        L = self._mio()
        if L.get("annullato"):
            # 29/11: annullato durante il piano, il thread proseguiva e generava comunque fotogramma e clip.
            raise RuntimeError("annullato dall'utente")
        if fase:
            L["fase"] = fase
        L["eventi"].append(f"{time.strftime('%H:%M:%S')} {testo}")
        if L is self._lavoro:
            self._salva_stato()
        print(f"[VIDEO_LOOP] {testo}", flush=True)

    # ── ComfyUI ──────────────────────────────────────────────────────────────────────────────
    def _esegui(self, grafo: dict, timeout_s: int) -> dict:
        r = requests.post(f"{self.valves.comfyui_url}/prompt", json={"prompt": grafo, "client_id": "video_loop"}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"ComfyUI ha rifiutato il grafo: {r.text[:600]}")
        pid = r.json()["prompt_id"]
        self._mio()["prompt_id"] = pid
        fine = time.time() + timeout_s
        while time.time() < fine:
            time.sleep(10)
            h = requests.get(f"{self.valves.comfyui_url}/history/{pid}", timeout=15).json()
            if pid in h:
                st = h[pid]["status"]
                if st.get("status_str") != "success":
                    errori = [m[1].get("exception_message", "") for m in st.get("messages", []) if m[0] == "execution_error"]
                    raise RuntimeError("ComfyUI: " + (errori[0][:400] if errori else st.get("status_str", "errore")))
                return h[pid]["outputs"]
        raise TimeoutError(f"ComfyUI non ha finito entro {timeout_s} s")

    def _esiste(self, sottocartella: str, nome: str) -> bool:
        q = urllib.parse.urlencode({"filename": nome, "subfolder": sottocartella, "type": "output"})
        try:
            return requests.head(f"{self.valves.comfyui_url}/view?{q}", timeout=10).status_code == 200
        except requests.RequestException:
            return False

    def _libera_comfy(self) -> None:
        requests.post(f"{self.valves.comfyui_url}/free", json={"unload_models": True, "free_memory": True}, timeout=30)

    @staticmethod
    def _template(nome: str) -> dict:
        with open(os.path.join(TEMPLATE_DIR, nome)) as f:
            return json.load(f)

    # ── Ollama ───────────────────────────────────────────────────────────────────────────────
    def _chiedi_piano(self, contenuto: str) -> dict:
        r = requests.post(f"{self.valves.ollama_url}/api/chat", timeout=self.valves.timeout_piano_s, json={
            "model": self.valves.model_piano, "stream": False, "think": False, "format": SCHEMA_PIANO,
            "options": {"temperature": 0.3, "num_ctx": 16384}, "messages": [{"role": "user", "content": contenuto}]})
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])

    def _problemi(self, piano: dict) -> list:
        """Controlli oggettivi sul piano; i problemi tornano al modello, che li corregge."""
        problemi = []
        descrizioni = " ".join([piano.get("ambiente", ""), piano.get("fotogramma", ""), " ".join(piano.get("regole", []))]
                               + [p.get("aspetto", "") for p in piano.get("personaggi", [])]
                               + [s.get("azione", "") for s in piano.get("scene", [])]).lower().split()
        inglesi = sum(w.strip(".,;:") in ("the", "and", "of", "a", "with", "in", "to", "his", "her", "at", "on", "is") for w in descrizioni)
        if descrizioni and inglesi / len(descrizioni) < 0.06:
            problemi.append("All descriptive fields (ambiente, fotogramma, regole, aspetto, azione, oggetti_fissi, stile_visivo, "
                            "negativo) must be written in English; only 'battuta' stays in the dialogue language.")
        for i, sc in enumerate(piano.get("scene", [])):
            n = len(sc.get("battuta", "").split())
            if n > self.valves.parole_per_clip:
                problemi.append(f"Shot {i}: the line has {n} words, more than {self.valves.parole_per_clip}: split it VERBATIM at a "
                                "natural pause across consecutive shots with the same speaker (adjust the actions accordingly).")
        return problemi

    def _dividi_battute(self, scene: list) -> list:
        """Ultima difesa: divide alla punteggiatura le battute ancora troppo lunghe, parola per parola."""
        risultato = []
        for sc in scene:
            parole = sc.get("battuta", "").split()
            if len(parole) <= self.valves.parole_per_clip:
                risultato.append(sc)
                continue
            pezzi, pezzo = [], []
            for w in parole:
                pezzo.append(w)
                if len(pezzo) >= self.valves.parole_per_clip or (len(pezzo) >= 5 and w[-1] in ".!?…;:"):
                    pezzi.append(pezzo); pezzo = []
            if pezzo:
                pezzi.append(pezzo)
            for j, pz in enumerate(pezzi):
                azione = sc["azione"] if j == 0 else f"{sc['chi_parla']} goes on speaking; the action continues: {sc['azione']}"
                risultato.append(dict(sc, azione=azione, battuta=" ".join(pz)))
        return risultato

    def _piano(self, richiesta: str, n_clip: Optional[int]) -> dict:
        massimo = self.valves.durata_max_s // self.valves.secondi_per_clip
        quante = (f"exactly {n_clip}" if n_clip else
                  f"as many as the dialogue and action need (pauses and looks included), between 1 and {massimo},")
        istruzioni = ISTRUZIONI_PIANO.replace("{quante}", quante).replace("{lezioni}", self._lezioni()) + richiesta
        piano = self._chiedi_piano(istruzioni)
        for _ in range(self.valves.correzioni_piano):
            problemi = self._problemi(piano)
            if not problemi:
                break
            self._evento("Piano da correggere: " + " | ".join(problemi)[:300])
            piano = self._chiedi_piano(istruzioni + "\n\nYOUR PREVIOUS PLAN:\n" + json.dumps(piano, ensure_ascii=False)
                                       + "\n\nFIX THESE PROBLEMS and return the complete corrected plan:\n- " + "\n- ".join(problemi))
        piano["scene"] = self._dividi_battute(piano["scene"])
        parlate = [sc for sc in piano["scene"] if sc.get("battuta", "").strip()]
        limite = n_clip or massimo
        if len(piano["scene"]) > limite and any(sc in parlate for sc in piano["scene"][limite:]):
            # 29/11: con il limite a 60 s tre battute del copione sparivano senza avviso.
            raise ValueError(f"Il copione richiede {len(piano['scene'])} clip ({len(piano['scene']) * self.valves.secondi_per_clip} s), "
                             f"oltre il limite di {limite}: nessuna battuta viene tagliata. Accorcia il copione o alza durata_max_s.")
        n_clip = n_clip or max(1, min(massimo, len(piano["scene"])))
        scene = piano["scene"][:n_clip]
        while len(scene) < n_clip:   # il modello ne ha scritte meno: si allunga l'ultima azione senza battute
            scene.append({"azione": scene[-1]["azione"] if scene else "the scene continues", "chi_parla": "", "battuta": ""})
        piano["scene"] = scene
        return piano

    @staticmethod
    def _lezioni() -> str:
        testi = []
        for f in (LEZIONI, LEZIONI_AGGIUNTE):
            try:
                with open(f) as fh:
                    testi.append(fh.read().strip())
            except OSError:
                pass
        return "\n\n".join(testi) or "(none yet)"

    @staticmethod
    def _testo_fotogramma(piano: dict, evitare: str = "") -> str:
        # Z-Image disegna alla lettera "tripod shot" (29/11: una cinepresa su treppiede in mezzo alla taverna): le frasi
        # sull'inquadratura restano nel video, non nell'immagine. Gli oggetti fissi non entrano: ci sono quelli che il
        # piano mette nel primo fotogramma (29/11: le caraffe erano gia' sul tavolo prima che l'oste le portasse).
        frasi = re.split(r"(?<=[.!?])\s+", piano["fotogramma"])
        scena = " ".join(f for f in frasi if not re.search(r"\b(camera|tripod|shot|lens|framing|frame)\b", f, re.I))
        persone = " ".join(f"{p['aspetto'].rstrip('.')}." for p in piano["personaggi"])
        return (f"{piano.get('stile_visivo') or STILE_CINEMA} {piano['ambiente']} {scena} {persone} "
                "No film crew, no cameras, no tripods, no modern objects anywhere; nobody looks at the viewer." + evitare)

    def _controlla_fotogramma(self, percorso: str, piano: dict) -> list:
        """Il modello di visione guarda il fotogramma: problemi da evitare nel tentativo successivo ([] = va bene)."""
        if not self.valves.ollama_url_aux:
            return []
        sotto, nome = percorso.rsplit("/", 1)
        img = requests.get(f"{self.valves.comfyui_url}/view", params={"filename": nome, "subfolder": sotto, "type": "output"}, timeout=30)
        schema = {"type": "object", "properties": {"modern_objects": {"type": "array", "items": {"type": "string"}},
                                                    "film_equipment_visible": {"type": "boolean"},
                                                    "people_looking_into_camera": {"type": "integer"}},
                  "required": ["modern_objects", "film_equipment_visible", "people_looking_into_camera"]}
        try:
            r = requests.post(f"{self.valves.ollama_url_aux}/api/chat", timeout=180, json={
                "model": self.valves.model_visione, "stream": False, "format": schema, "options": {"temperature": 0},
                "messages": [{"role": "user", "images": [base64.b64encode(img.content).decode()], "content":
                    f"This should be a still from a film with this setting: {piano['ambiente']} Look carefully at the image. "
                    "modern_objects: objects clearly visible in the image that do not belong to that period and place (empty "
                    "list if you are not sure). film_equipment_visible: is a movie camera or a tripod of the film crew visible? "
                    "people_looking_into_camera: how many people look straight at the viewer?"}]})
            esito = json.loads(r.json()["message"]["content"])
        except (requests.RequestException, ValueError, KeyError):
            return []
        # 29/11: con la domanda fissa sul Settecento un taxi veniva scartato in una scena di New York di oggi.
        problemi = [f"no {o}" for o in esito.get("modern_objects", [])[:5]]
        if esito.get("film_equipment_visible"):
            problemi.append("no film camera or tripod in the room")
        if esito.get("people_looking_into_camera", 0) > 0:
            problemi.append("nobody looks into the camera, everyone looks at what they are doing")
        return problemi

    def _libera_llm(self) -> int:
        try:
            caricati = requests.get(f"{self.valves.ollama_url}/api/ps", timeout=10).json().get("models", [])
        except requests.RequestException:
            return 0
        for m in caricati:
            requests.post(f"{self.valves.ollama_url}/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=60)
        return len(caricati)

    # ── costruzione dei testi della scena ────────────────────────────────────────────────────
    @staticmethod
    def _stile(piano: dict) -> str:
        fissi = " ".join(f"The same character in every shot, {p['nome']}: {p['aspetto']}." for p in piano["personaggi"])
        oggetti = " ".join(f"The same object in every shot: {o}." for o in piano["oggetti_fissi"])
        regole = " ".join(r.strip().rstrip(".") + "." for r in piano.get("regole", []) if r.strip())
        stile = piano.get("stile_visivo", "").strip() or STILE_CINEMA
        return f"{stile} {piano['ambiente']} {fissi} {oggetti} {regole} {REGOLE_BASE}"

    @staticmethod
    def _copione(piano: dict) -> str:
        lingua = LINGUE.get(piano["lingua_dialoghi"], "Italian")
        voci = {p["nome"].lower(): p["voce"] for p in piano["personaggi"]}
        righe = []
        for i, s in enumerate(piano["scene"]):
            testo = s["azione"].strip()
            if s.get("battuta", "").strip():
                battuta = s["battuta"].strip().replace('"', "'")
                chi = s.get("chi_parla") or "One character"
                voce = voci.get(chi.lower(), "a natural human voice")
                testo += (f" {chi[0].upper() + chi[1:]} says in {lingua}, with {voce}: \"{battuta}\" Only {chi}'s lips move, "
                          "exactly with the words, while the others keep moving naturally.")
            righe.append(f"{i:02d} | {testo}")
        return "\n".join(righe)

    # ── il lavoro completo, in background ────────────────────────────────────────────────────
    def _pronti(self, cartella: str, n: int) -> int:
        """Quanti clip consecutivi (dal primo) sono gia' salvati: base della ripresa."""
        k = 0
        while k < n and self._esiste(cartella, f"clip_{k + 1:05d}_.mp4"):
            k += 1
        return k

    def _lavora(self, richiesta: str, durata: Optional[int], riprendi: bool = False) -> None:
        v, L = self.valves, self._lavoro
        self._locale.lavoro = L
        cartella = f"video/{L['id']}"
        try:
            # ComfyUI e Ollama condividono la 3090: prima del piano si svuota ComfyUI (29/11: con Z-Image ancora caricato il
            # modello da 27B finiva in parte su CPU e il piano andava in timeout), dopo il piano si scaricano gli LLM.
            self._libera_comfy()
            if riprendi and L.get("piano"):
                piano = L["piano"]
                self._evento(f"Ripresa del lavoro: piano gia' pronto ({len(piano['scene'])} clip)", "piano")
            else:
                richiesti = max(1, durata // v.secondi_per_clip) if durata else None
                self._evento(f"Piano della scena con {v.model_piano}", "piano")
                piano = self._piano(richiesta, richiesti)
            n_clip = len(piano["scene"])
            durata = n_clip * v.secondi_per_clip
            L["piano"], L["durata_s"] = piano, durata
            battute = sum(1 for sc in piano["scene"] if sc.get("battuta", "").strip())
            self._evento(f"Piano pronto: «{piano['titolo']}», {n_clip} clip ({durata} s), {battute} con dialogo in "
                         f"{LINGUE.get(piano['lingua_dialoghi'], '?')}")
            if v.libera_llm_prima:
                self._evento(f"Liberati {self._libera_llm()} modelli di Ollama dalla VRAM")

            if riprendi and L.get("fotogramma"):
                self._evento(f"Fotogramma gia' pronto: {L['fotogramma']}", "fotogramma")
            else:
                self._evento("Fotogramma di partenza (Z-Image)", "fotogramma")
                evitare = ""
                for tentativo in range(1, v.tentativi_fotogramma + 1):
                    z = self._template("fotogramma_zimage.json")
                    z["5"]["inputs"]["text"] = self._testo_fotogramma(piano, evitare)
                    z["8"]["inputs"]["seed"] = random.randint(1, 2**31)
                    z["10"]["inputs"]["filename_prefix"] = f"{cartella}/partenza"
                    out = self._esegui(z, 900)
                    img = next(i for o in out.values() for i in o.get("images", []))
                    L["fotogramma"] = f"{img['subfolder']}/{img['filename']}"
                    problemi = self._controlla_fotogramma(L["fotogramma"], piano)
                    if not problemi:
                        break
                    self._evento(f"Fotogramma {tentativo}: da rifare ({'; '.join(problemi)})")
                    evitare = " Avoid strictly: " + "; ".join(problemi) + "."
                self._evento(f"Fotogramma pronto: {L['fotogramma']}")

            fatti = self._pronti(f"{cartella}/clip_720p", n_clip) if riprendi else 0
            if fatti < n_clip:
                self._evento(f"Scena: clip {fatti + 1}-{n_clip} di {n_clip} con LTX-2.3, voce e suoni", "clip")
                s = self._template("scena_ltx.json")
                s["80"]["inputs"]["value"] = self._copione(piano)
                s["81"]["inputs"]["value"] = self._stile(piano)
                if piano.get("negativo", "").strip():
                    s["85"]["inputs"]["value"] += ", " + piano["negativo"].strip().strip(",")
                s["56"]["inputs"]["image"] = f"{L['fotogramma']} [output]"
                if fatti:   # ripresa: dall'ultimo frame salvato, stessi seed (il seed di ogni clip e' il suo indice)
                    s["56"]["inputs"]["image"] = f"{cartella}/clip_720p/ultimo_frame_{fatti:05d}_.png [output]"
                    s["68"]["inputs"] = {"mode": "For", "mode.start_iteration_index": fatti, "mode.max_iteration": n_clip,
                                         "mode.step": 1, "cache_iterations": False, "initial_iteration_value": ["56", 0]}
                else:
                    s["68"]["inputs"]["mode.num_iterations"] = n_clip
                s["58"]["inputs"]["filename_prefix"] = f"{cartella}/clip_720p/clip"
                s["79"]["inputs"]["filename_prefix"] = f"{cartella}/clip_720p/ultimo_frame"
                L["copione"] = s["80"]["inputs"]["value"]
                self._esegui(s, v.timeout_lavoro_s)
            self._evento("Clip pronti")

            if v.ingrandimento_1080p:
                # Un clip per richiesta, con ComfyUI svuotato prima di ognuna. 29/11: LTX e SeedVR2 nello stesso loop
                # esaurivano la RAM al secondo clip; SeedVR2 da solo in un loop di 18 clip faceva crescere ComfyUI fino
                # all'OOM killer al quindicesimo (anche con 16 GB di swap in piu').
                fatti = self._pronti(f"{cartella}/clip_1080p", n_clip)
                self._evento(f"Ingrandimento a 1440x1080 con SeedVR2: clip {fatti + 1}-{n_clip}", "ingrandimento")
                for i in range(fatti, n_clip):
                    self._libera_comfy()
                    u = self._template("ingrandimento_seedvr2.json")
                    for k in ("1", "3", "4"):
                        u[k]["inputs"]["cartella"] = f"{cartella}/clip_720p"
                    u["2"]["inputs"].update({"mode.start_iteration_index": i, "mode.max_iteration": i + 1})
                    u["10"]["inputs"]["filename_prefix"] = f"{cartella}/clip_1080p/clip"
                    self._esegui(u, 1800)
                    self._evento(f"Clip {i + 1}/{n_clip} a 1080p")
            self._libera_comfy()

            musica = ""
            if piano.get("musica", "").strip():
                self._evento("Musica (ACE-Step 1.5)", "musica")
                m = self._template("musica_acestep.json")
                m["94"]["inputs"].update(tags=piano["musica"] + " Instrumental only, no vocals. Cinematic underscore meant to sit under dialogue.",
                                         bpm=max(40, min(200, int(piano.get("bpm") or 90))), duration=float(durata),
                                         keyscale=piano.get("tonalita") or "D minor")
                m["98"]["inputs"]["seconds"] = float(durata)
                seme = random.randint(1, 2**31)
                m["94"]["inputs"]["seed"] = seme; m["3"]["inputs"]["seed"] = seme
                m["107"]["inputs"]["filename_prefix"] = f"{cartella}/musica"
                try:
                    out = self._esegui(m, 900)
                    aud = next(a for o in out.values() for a in o.get("audio", []))
                    musica = f"{aud['subfolder']}/{aud['filename']}"
                except Exception as e:   # senza musica la scena resta valida: voci e suoni ci sono
                    self._evento(f"Musica non riuscita ({e}): montaggio senza musica")
            else:
                self._evento("Nessuna colonna sonora richiesta: solo voci e ambiente")

            self._evento("Montaggio" + (": clip + musica sotto i dialoghi" if musica else " dei clip"), "montaggio")
            mt = self._template("montaggio.json")
            mt["1"]["inputs"].update(cartella_clip=f"{cartella}/clip_1080p" if v.ingrandimento_1080p else f"{cartella}/clip_720p",
                                     musica=musica, volume_musica_db=v.volume_musica_db,
                                     abbassamento_sotto_voce=v.abbassamento_sotto_voce, file_uscita=f"{cartella}/finale.mp4")
            self._esegui(mt, 600)
            L["finale"] = f"{cartella}/finale.mp4"
            self._evento("Scena finita", "finito")
        except Exception as e:
            L["errore"] = L.get("errore") or str(e)
            L["fase"] = "errore"
            L["eventi"].append(f"{time.strftime('%H:%M:%S')} Errore: {L['errore']}")
            if L is self._lavoro:
                self._salva_stato()
        self._scrivi_diario()

    def _scrivi_diario(self) -> None:
        """Resoconto del lavoro (tempi di ogni fase, esito): base per le prossime lezioni."""
        L = self._mio()
        os.makedirs(os.path.dirname(DIARIO), exist_ok=True)
        with open(DIARIO, "a") as f:
            f.write(f"\n## {L['id']} — {L.get('piano', {}).get('titolo', '?')} — {L['fase']}\n")
            f.write(f"Richiesta: {L['richiesta'][:300]}\n")
            f.writelines(f"- {e}\n" for e in L["eventi"])

    # ── testi per la chat ────────────────────────────────────────────────────────────────────
    def _link(self, percorso: str) -> str:
        sotto, nome = percorso.rsplit("/", 1)
        return f"{self.valves.url_pubblico_view}?" + urllib.parse.urlencode({"filename": nome, "subfolder": sotto, "type": "output"})

    def _resoconto(self) -> str:
        L = self._lavoro
        if not L:
            return "Nessun lavoro video. Avvia con `/video <descrizione della scena>`."
        minuti = (time.time() - L["inizio"]) / 60
        righe = [f"🎬 **Lavoro `{L['id']}`** — fase: **{L['fase']}** — {minuti:.0f} min", f"*Richiesta:* {L['richiesta']}", ""]
        if L.get("piano") and L["fase"] in ("clip", "ingrandimento"):
            cartella = f"video/{L['id']}/" + ("clip_720p" if L["fase"] == "clip" else "clip_1080p")
            pronti = sum(self._esiste(cartella, f"clip_{i:05d}_.mp4") for i in range(1, len(L["piano"]["scene"]) + 1))
            righe.append(f"Clip pronti: **{pronti}/{len(L['piano']['scene'])}**\n")
        righe += [f"- {e}" for e in L["eventi"][-8:]]
        if L.get("fotogramma"):
            righe.append(f"\n🖼️ [Fotogramma di partenza]({self._link(L['fotogramma'])})")
        if L.get("finale"):
            righe.append(f"\n✅ **[Scarica il video]({self._link(L['finale'])})**  (`ComfyUI/output/{L['finale']}`)")
        if L.get("errore"):
            righe.append(f"\n❌ {L['errore']}")
        return "\n".join(righe)

    def pipe(self, user_message: str, model_id: str, messages: list, body: dict) -> Union[str, Iterator[str]]:
        testo = user_message.strip()
        comando = testo.split()[0].lower() if testo else ""
        if comando in ("", "stato", "status"):
            return self._resoconto()
        if comando in ("lezione", "lezioni"):
            nuova = testo[len(testo.split()[0]):].strip()
            if not nuova:
                return "📚 **Lezioni per le scene video**\n\n" + self._lezioni()
            os.makedirs(os.path.dirname(LEZIONI_AGGIUNTE), exist_ok=True)
            with open(LEZIONI_AGGIUNTE, "a") as f:
                f.write(f"- ({time.strftime('%d/%m/%Y')}) {nuova}\n")
            return f"📚 Lezione aggiunta: i prossimi piani ne terranno conto.\n\n> {nuova}"
        if comando in ("riprendi", "resume"):
            quale = testo.split()[1] if len(testo.split()) > 1 else ""
            with self._lock:
                if quale and (not self._lavoro or self._lavoro["id"] != quale):
                    if self._lavoro and self._lavoro["fase"] not in ("finito", "errore"):
                        return "⏳ C'e' gia' una scena in lavorazione.\n\n" + self._resoconto()
                    try:
                        with open(os.path.join(ARCHIVIO, f"{os.path.basename(quale)}.json")) as fh:
                            self._lavoro = json.load(fh)
                    except (OSError, ValueError):
                        return f"Lavoro `{quale}` non trovato nell'archivio."
                L = self._lavoro
                if not L or L["fase"] == "finito" or not L.get("piano"):
                    return "Nessun lavoro da riprendere (serve un lavoro interrotto con il piano gia' pronto)."
                if L["fase"] != "errore":
                    return "⏳ Il lavoro e' ancora in corso.\n\n" + self._resoconto()
                for k in ("annullato", "errore"):
                    L.pop(k, None)
                L["fase"] = "ripresa"
                self._salva_stato()
                threading.Thread(target=self._lavora, args=(L["richiesta"], L.get("durata_s"), True), daemon=True).start()
            return f"🔁 Lavoro `{L['id']}` ripreso dall'ultimo punto completato. `/video stato` per seguirlo."
        if comando in ("annulla", "stop"):
            if not self._lavoro or self._lavoro["fase"] in ("finito", "errore"):
                return "Nessun lavoro video in corso."
            requests.post(f"{self.valves.comfyui_url}/interrupt", timeout=10)
            requests.post(f"{self.valves.comfyui_url}/queue", json={"clear": True}, timeout=10)
            L = self._lavoro
            L.update(annullato=True, errore="annullato dall'utente", fase="errore")
            L["eventi"].append(f"{time.strftime('%H:%M:%S')} Annullato: ComfyUI interrotto e coda svuotata; il lavoro si ferma alla fase successiva")
            self._salva_stato()
            return "🛑 Lavoro annullato."
        with self._lock:
            if self._lavoro and self._lavoro["fase"] not in ("finito", "errore"):
                return "⏳ C'e' gia' una scena in lavorazione.\n\n" + self._resoconto()
            durata = None                        # senza numero: la durata la decide il piano dai dialoghi
            primo = testo.split()[0]
            if primo.rstrip("s").isdigit():      # "/video 20s descrizione" sceglie la durata
                durata = int(primo.rstrip("s"))
                testo = testo[len(primo):].strip()
                durata = max(self.valves.secondi_per_clip, min(self.valves.durata_max_s, durata))
                durata -= durata % self.valves.secondi_per_clip
            self._lavoro = {"id": time.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:4], "richiesta": testo, "durata_s": durata,
                            "inizio": time.time(), "fase": "avvio", "eventi": []}
            self._salva_stato()
            threading.Thread(target=self._lavora, args=(testo, durata), daemon=True).start()
        quanto = f"di {durata} s" if durata else "(durata decisa dal copione)"
        return (f"🎬 **Video Loop v1.0.0** — scena {quanto} avviata (lavoro `{self._lavoro['id']}`).\n\n"
                "Piano della scena, fotogramma, clip con voci e suoni, musica e montaggio girano in background: "
                "con il passaggio a 1080p servono circa 4–5 minuti per ogni 5 s di video.\n\n"
                "Scrivi `/video stato` per vedere a che punto e' e per il link al video finito, `/video annulla` per fermarlo, "
                "`/video lezione <testo>` per insegnare qualcosa ai prossimi piani.")
