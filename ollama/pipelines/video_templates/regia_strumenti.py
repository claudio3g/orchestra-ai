"""
regia_strumenti.py – strumenti di regia per Orchestra (immagine iniziale, controlli visivi, scambio di persone,
fotogramma finale, clip guidati, ingrandimento) sulla previz di una scena.

Ogni strumento fa UN passo e restituisce un dict JSON (esito, file prodotti, misure) che il modello regista legge
per decidere il passo successivo. Il lavoro pesante lo fanno gli script della scena (cartella SCENA, fuori da git)
su ComfyUI; i controlli visivi usa il modello con visione sulla GPU ausiliaria (Ollama aux).
Gira sia nel container ai-pipelines-session (/app/ai) sia sull'host (~/ai-sessioni).
"""
import base64
import glob
import io
import json
import os
import subprocess
import sys
import time

import numpy as np
import requests
from PIL import Image, ImageFilter

ROOT = "/app/ai" if os.path.isdir("/app/ai/ComfyUI") else os.path.expanduser("~/ai-sessioni")
COMFY = os.environ.get("COMFY_URL", "http://172.19.0.1:8188" if ROOT == "/app/ai" else "http://127.0.0.1:8188")
VISIONE_URL = os.environ.get("OLLAMA_AUX_URL", "http://127.0.0.1:11436")
VISIONE_MODELLO = os.environ.get("REGIA_VISIONE", "qwen3.5:9b")
OUT = f"{ROOT}/ComfyUI/output"
INP = f"{ROOT}/ComfyUI/input"
TEMPI = "/app/logs/regia_tempi.jsonl" if ROOT == "/app/ai" else os.path.join(ROOT, "logs", "regia_tempi.jsonl")


class Scena:
    """Risorse di una scena previz: cartella degli script, render, mappe e riferimenti (nomi relativi a input/output)."""

    def __init__(self, cartella="ComfyUI/user/default/prove_blender_previz", render="render_v13", testi="testi_locanda",
                 profondita0="previz/v13_depthlin_0000.png", posa0="previz/v13_pose_0000.png",
                 guida="previz/v13_depth_clip{n}.mp4", scheda="previz/scheda_v4.png [output]",
                 profondita_finale="previz/v13_depthlin_0120.png",
                 maschera_oggetti="previz/v13_maschera_oggetti.png",
                 maschera_oggetti_sfumata="previz/v13_maschera_oggetti_sfumata.png",
                 riferimenti=None, testo_iniziale="FOTOGRAMMA_0_V13"):
        self.dir = os.path.join(ROOT, cartella)
        self.render = os.path.join(self.dir, render)
        self.testi, self.profondita0, self.posa0, self.guida, self.scheda = testi, profondita0, posa0, guida, scheda
        self.profondita_finale, self.maschera_oggetti = profondita_finale, maschera_oggetti
        self.maschera_oggetti_sfumata, self.testo_iniziale = maschera_oggetti_sfumata, testo_iniziale
        self.riferimenti = riferimenti or {"oste": "previz/rif_O.png", "A": "previz/rif_A.png", "B": "previz/rif_B.png"}
        with open(os.path.join(self.render, "pose_keypoints.json")) as f:
            self.punti = json.load(f)
        with open(os.path.join(self.render, "oggetti_riquadri.json")) as f:
            self.oggetti = json.load(f)


SIGLE = {"oste": "O", "A": "A", "B": "B"}
LAVORO = "previz/regia"                    # sottocartella di output/ e input/ per i file degli strumenti


# ── utilita' ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _percorso_output(nome):
    return os.path.join(OUT, nome.replace(" [output]", ""))


def _carica_su_comfy(dati, nome, tipo):
    """Scrive un file nelle cartelle di ComfyUI tramite la sua API (nel container /app/ai e' in sola lettura)."""
    r = requests.post(f"{COMFY}/upload/image", timeout=120, files={"image": (nome, dati)},
                      data={"subfolder": LAVORO, "type": tipo, "overwrite": "true"})
    r.raise_for_status()
    return f"{LAVORO}/{r.json()['name']}"


def _in_input(nome_output):
    """Copia un file di output/ in input/ (LoadImage/LoadVideo leggono da input/) e restituisce il nome per input/."""
    with open(_percorso_output(nome_output), "rb") as f:
        return _carica_su_comfy(f.read(), os.path.basename(nome_output), "input")


def _ultimo(prefisso, estensione):
    trovati = sorted(glob.glob(os.path.join(OUT, f"{prefisso}_*.{estensione}")), key=os.path.getmtime)
    if not trovati:
        raise RuntimeError(f"nessun file {prefisso}_*.{estensione} in output/")
    return os.path.relpath(trovati[-1], OUT)


def _script(scena, comando, ambiente=None, timeout=3600):
    env = {**os.environ, "COMFY_URL": COMFY, "TESTI": scena.testi, "TEMPI_FILE": TEMPI, **(ambiente or {})}
    r = subprocess.run([sys.executable, *comando], cwd=scena.dir, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1][:600])
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""


def _riquadro_persona(scena, chi, frame=0, margine=(120, 120)):
    nome = SIGLE.get(chi, chi)
    p = next(p for p in scena.punti["frames"][frame] if p["nome"] == nome)["punti"]
    xs = [q[0] for q in p]; ys = [q[1] for q in p]
    return [max(0, min(xs) - margine[0]), max(0, min(ys) - margine[1]), max(xs) + margine[0], max(ys) + margine[1]]


def _carica(nome_output, altezza=720):
    """Immagine RGB; i fotogrammi dei clip (1280x768) si riportano a 1280x720 togliendo 24 px sopra e sotto."""
    im = Image.open(_percorso_output(nome_output)).convert("RGB")
    if im.size == (1280, 768) and altezza == 720:
        im = im.crop((0, 24, 1280, 744))
    return im


def _guarda(im, domanda, schema_campi):
    """Chiede al modello con visione (GPU ausiliaria) una risposta JSON con i campi indicati."""
    buf = io.BytesIO(); im.save(buf, format="JPEG", quality=92)
    r = requests.post(f"{VISIONE_URL}/api/chat", timeout=180, json={
        "model": VISIONE_MODELLO, "stream": False, "think": False, "format": "json", "options": {"temperature": 0},
        "messages": [{"role": "user", "content": f"{domanda}\nAnswer ONLY with JSON with these fields: {schema_campi}",
                      "images": [base64.b64encode(buf.getvalue()).decode()]}]})
    r.raise_for_status()
    try:
        return json.loads(r.json()["message"]["content"])
    except (KeyError, ValueError):
        return {"errore": "risposta non JSON", "testo": r.json().get("message", {}).get("content", "")[:300]}


def _salva(im, nome):
    buf = io.BytesIO(); im.save(buf, format="PNG")
    return _carica_su_comfy(buf.getvalue(), f"{nome}_{time.strftime('%H%M%S')}.png", "output")


# ── strumenti ───────────────────────────────────────────────────────────────────────────────────────────────────────
def fotogramma_iniziale(scena, seed, aggiunta=""):
    """Immagine iniziale da previz (Z-Image + ControlNet profondita' 0.7 + posa 0.6), 1280x720."""
    nome = f"{LAVORO}/iniziale_s{seed}"
    _script(scena, ["cn_fotogramma.py", "--controllo", scena.profondita0, scena.posa0, "--forza", "0.7", "0.6",
                    "--larghezza", "1280", "--altezza", "720", "--seed", str(seed), "--nome", nome],
            {"TESTO_F0": scena.testo_iniziale, "TESTO_EXTRA": aggiunta}, timeout=900)
    return {"immagine": _ultimo(nome, "png")}


def controlla_oste(scena, immagine, frame=0):
    """Ritaglio attorno al punto in cui la previz mette l'oste: c'e' lui? e' DIETRO il bancone? cosa tiene?"""
    x0, y0, x1, y1 = _riquadro_persona(scena, "oste", frame, (170, 90))
    im = _carica(immagine).crop((int(x0), int(max(0, y0 - 40)), int(x1), int(min(720, y1 + 200))))
    r = _guarda(im, "This is a crop of a dark 18th-century tavern. Look at the grey-haired man wearing a white apron "
                    "near the bar counter.",
                "{\"man_with_apron_present\": bool, \"apron_bottom_edge_visible\": bool, \"legs_or_feet_visible\": bool, "
                "\"objects_in_his_hands\": \"short description\", \"material_of_objects_in_hands\": "
                "\"metal|glass|ceramic|none|unclear\", \"number_of_objects_in_hands\": int}")
    # regola oggettiva (verificata): i modelli sbagliano la domanda diretta davanti/dietro, ma vedono bene orlo e gambe
    r["dietro_il_bancone"] = bool(r.get("man_with_apron_present")) and not (r.get("apron_bottom_edge_visible")
                                                                           or r.get("legs_or_feet_visible"))
    r["boccali_di_peltro"] = r.get("material_of_objects_in_hands") == "metal" and r.get("number_of_objects_in_hands") == 2
    sala = _carica(immagine).crop((240, 90, 1280, 560)).resize((1386, 626))      # tutta la sala e il bancone, ingranditi
    tutti = _guarda(sala, "Part of a tavern at night. Count every person whose apron (of ANY colour: white, grey, "
                    "brown) is visible hanging over the legs, i.e. people standing in the room in front of the counter "
                    "wearing an apron. People behind the counter, whose legs are hidden, do not count.",
                    "{\"people_with_apron_over_legs\": int, \"who\": \"short\"}")
    vestiti = _guarda(sala, "Part of a tavern at night. Count every man dressed like a barman or innkeeper: white "
                      "shirt with rolled-up sleeves AND a waistcoat, with or without a visible apron, standing anywhere "
                      "(behind or in front of the counter). Seated customers in coats do not count.",
                      "{\"men_dressed_like_innkeeper\": int}")
    r["vestiti_da_oste"] = vestiti.get("men_dressed_like_innkeeper")
    r["altri_col_grembiule"] = tutti.get("people_with_apron_over_legs")
    r["nessun_altro_grembiule"] = (r["dietro_il_bancone"] and tutti.get("people_with_apron_over_legs") == 0
                                   and vestiti.get("men_dressed_like_innkeeper") == 1)
    return r


def controlla_tavolo(scena, immagine, frame=0):
    """Oggetti in piedi sul tavolo dei marinai (zona dalla previz). All'inizio: solo candeliere e bussola."""
    xs = [v[0] for v in scena.oggetti["120"].values()] + [v[2] for v in scena.oggetti["120"].values()]
    ys = [v[1] for v in scena.oggetti["120"].values()] + [v[3] for v in scena.oggetti["120"].values()]
    box = (int(min(xs) - 70), int(min(ys) - 25), int(max(xs) + 70), int(max(ys) + 45))   # niente tavoli sullo sfondo
    im = _carica(immagine).crop(box)
    r = _guarda(im, "Crop of a tavern table at night. Count only drinking vessels that STAND UP on the table in the "
                    "foreground: tankards, mugs, glasses, cups, jugs (objects with height and an opening on top). Do NOT "
                    "count flat things: a compass, coins, dishes, plates, the map, the candle or its candlestick. Ignore "
                    "hands and anything far in the background. Also say what else is visible.",
                "{\"vessels_on_table\": int, \"vessels_description\": \"short\", \"vessels_material\": "
                "\"metal|glass|ceramic|mixed|none\", \"candle_visible\": bool, \"map_visible\": bool, "
                "\"hands_of_both_sailors_visible\": bool, \"smudges_or_damaged_areas\": bool}")
    # integrita': se uno strumento ha rovinato la zona, candela/mappa/mani spariscono o compaiono macchie
    r["tavolo_integro"] = bool(r.get("candle_visible") and r.get("map_visible")
                               and r.get("hands_of_both_sailors_visible") and not r.get("smudges_or_damaged_areas"))
    return r


def togli_oggetto(scena, immagine, riquadro):
    """(Non offerto al regista: il 1/12 l'ha usato su tutta la zona del tavolo e ha cancellato mani e candela.) Toglie un oggetto piccolo (es. un bicchiere) ricostruendo lo sfondo da una striscia pulita a destra del riquadro."""
    x0, y0, x1, y1 = [int(v) for v in riquadro]
    a = np.asarray(_carica(immagine)).astype(np.float32)
    src = np.asarray(Image.fromarray(a[y0:y1, x1:x1 + max(8, (x1 - x0) // 2)].astype(np.uint8)).resize((x1 - x0, y1 - y0)))
    m = Image.new("L", (a.shape[1], a.shape[0]), 0)
    m.paste(255, (x0 + 4, y0 + 4, x1 - 4, y1 - 4))
    m = np.asarray(m.filter(ImageFilter.GaussianBlur(4))).astype(np.float32)[..., None] / 255
    b = a.copy(); b[y0:y1, x0:x1] = src
    return {"immagine": _salva(Image.fromarray((a * (1 - m) + b * m).astype(np.uint8)), "pulita")}


def scambia_persona(scena, immagine, chi, seed=1):
    """Sostituisce UNA persona (oste, A, B) con quella della scheda (Qwen-Image-Edit) e ricompone SOLO la sua zona
    sull'originale: le modifiche in catena degradano l'immagine, quindi ogni scambio parte dall'originale."""
    testo = {"oste": "QWEN_SCAMBIO_O", "A": "QWEN_SCAMBIO_A", "B": "QWEN_SCAMBIO_B"}[chi]
    nome = f"{LAVORO}/scambio_{chi}_s{seed}"
    _script(scena, ["qwen_fotogramma.py", "--previz", _in_input(immagine), "--scheda", scena.riferimenti[chi],
                    "--testo", testo, "--larghezza", "1280", "--altezza", "720", "--seed", str(seed), "--nome", nome],
            timeout=1200)
    orig = np.asarray(_carica(immagine)).astype(np.float32)
    mod = np.asarray(_carica(_ultimo(nome, "png")).resize((orig.shape[1], orig.shape[0]))).astype(np.float32)
    x0, y0, x1, y1 = [int(v) for v in _riquadro_persona(scena, chi)]
    box = np.zeros(orig.shape[:2], np.float32); box[max(0, y0):y1, max(0, x0):x1] = 1
    diff = Image.fromarray((np.abs(mod - orig).mean(2) > 10).astype(np.uint8) * 255)
    diff = diff.filter(ImageFilter.MaxFilter(41)).filter(ImageFilter.MaxFilter(21)).filter(ImageFilter.MinFilter(21))
    m = Image.fromarray((box * (np.asarray(diff) > 0) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(14))
    m = np.asarray(m).astype(np.float32)[..., None] / 255
    return {"immagine": _salva(Image.fromarray((orig * (1 - m) + mod * m).astype(np.uint8)), f"scambiata_{chi}")}


def fotogramma_finale(scena, immagine, seed=5):
    """Stato finale del tavolo: l'immagine iniziale con le zone dei boccali ridisegnate (ControlNet in inpaint sulla
    profondita' del fotogramma finale della previz) e lo STESSO boccale copiato in tutte le posizioni."""
    testo = ("Photorealistic film still, dark 18th-century tavern at night, candlelight. On the rough wooden table "
             "stands a plain opaque dull grey pewter tankard with a handle, matte old metal with small dents, no "
             "decoration, not glass, filled with beer.")
    nome = f"{LAVORO}/finale_s{seed}"
    _script(scena, ["cn_ritocca.py", f"{immagine} [output]", scena.maschera_oggetti_sfumata, scena.profondita_finale,
                    testo, "--forza", "0.8", "--seed", str(seed), "--nome", nome], timeout=900)
    im = np.asarray(_carica(_ultimo(nome, "png"))).astype(np.float32)
    riq = list(scena.oggetti["120"].values())
    bx0, by0, bx1, by1 = [int(v) for v in riq[-1]]
    src = im[by0 - 12:by1 + 4, bx0 - 8:bx1 + 8].copy()
    h, w = src.shape[:2]
    mm = Image.new("L", (w, h), 0); mm.paste(255, (5, 3, w - 5, h - 3))
    mm = np.asarray(mm.filter(ImageFilter.GaussianBlur(3))).astype(np.float32)[..., None] / 255
    for ax0, ay0, _ax1, _ay1 in riq[:-1]:
        x0, y0 = int(ax0) - 8, int(ay0) - 12
        im[y0:y0 + h, x0:x0 + w] = im[y0:y0 + h, x0:x0 + w] * (1 - mm) + src * mm
    out = _salva(Image.fromarray(im.astype(np.uint8)), "finale")
    return {"immagine": out, "controllo_tavolo": controlla_tavolo(scena, out)}


def genera_clip(scena, immagine, finale, clip=1, seed=1, forza_scheda=1.0):
    """Clip LTX-2.3 1280x768 con voce: guida di profondita' 0.8 + scheda (Ingredients) + fotogramma finale mascherato."""
    nome = f"regia/clip{clip}_s{seed}"
    riga = _script(scena, ["genera_clip.py", "--clip", str(clip), "--guida", scena.guida.format(n=clip), "--forza", "0.8",
                           "--immagine", f"{immagine} [output]", "--ingredienti", scena.scheda, "--forza_guida_ing", str(forza_scheda),
                           "--finale", f"{finale} [output]", "--maschera_finale", scena.maschera_oggetti,
                           "--larghezza", "1280", "--altezza", "768", "--seed", str(seed), "--nome", nome], timeout=1800)
    info = json.loads(riga)
    return {"video": _ultimo(f"previz/{nome}", "mp4"), "secondi": info["secondi"],
            "ram_disponibile_min_mib": info["ram_disponibile_min_mib"]}


def _fotogrammi(video, indici):
    """Estrae fotogrammi di un video con ComfyUI (il container non ha ffmpeg)."""
    sorgente = _in_input(video)
    g = {"1": {"class_type": "LoadVideo", "inputs": {"file": sorgente}},
         "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}}}
    pref = f"{LAVORO}/fotogrammi_{time.strftime('%H%M%S')}"
    for k, i in enumerate(indici):
        g[f"f{k}"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["2", 0], "batch_index": i, "length": 1}}
        g[f"s{k}"] = {"class_type": "SaveImage", "inputs": {"images": [f"f{k}", 0], "filename_prefix": f"{pref}_{i:03d}"}}
    pid = requests.post(f"{COMFY}/prompt", json={"prompt": g}, timeout=30).json()["prompt_id"]
    for _ in range(300):
        h = requests.get(f"{COMFY}/history/{pid}", timeout=15).json()
        if pid in h:
            break
        time.sleep(2)
    return {i: _ultimo(f"{pref}_{i:03d}", "png") for i in indici}


def identita_oste(scena, fotogramma, frame):
    """Nel punto in cui la previz mette l'oste a quel frame: e' l'oste anziano della scheda o un'altra persona?"""
    x0, y0, x1, y1 = _riquadro_persona(scena, "oste", frame, (60, 60))
    im = _carica(fotogramma).crop((int(max(0, x0)), int(max(0, y0)), int(min(1280, x1)), int(min(720, y1))))
    r = _guarda(im.resize((im.width * 2, im.height * 2)), "Crop of a tavern scene. Describe the standing man who "
                "is walking or serving (the most visible standing man).",
                "{\"man_present\": bool, \"hair\": \"grey|white|dark|blond|bald|hidden\", \"age\": "
                "\"young|middle-aged|old\", \"wears_apron\": bool}")
    r["e_l_oste"] = bool(r.get("man_present")) and r.get("hair") in ("grey", "white") and r.get("age") != "young"
    return r


def _somiglianza_sfondo(fa, fb):
    """Correlazione della fascia alta (scaffali, pareti) tra due fotogrammi: a camera ferma resta > 0.8 (1/12: un clip
    con l'inquadratura che si stringeva dava ~0, i clip a camera ferma 0.9-0.99)."""
    a, b = (np.asarray(_carica(f).convert("L").resize((320, 180))).astype(float)[:70] for f in (fa, fb))
    a, b = (a - a.mean()) / (a.std() + 1e-6), (b - b.mean()) / (b.std() + 1e-6)
    return round(float((a * b).mean()), 3)


def controlla_clip(scena, video, indici=(0, 70, 88, 96, 104, 112, 120)):
    """Fotogramma per fotogramma: quanti boccali sul tavolo e di che materiale; posizione dell'oste all'inizio.
    Atteso per il clip 1: 0 boccali fino alla posa, poi esattamente 2 di metallo che non cambiano."""
    fot = _fotogrammi(video, list(indici))
    tavolo = {i: controlla_tavolo(scena, f) for i, f in fot.items()}
    conteggi = {i: t.get("vessels_on_table") for i, t in tavolo.items()}
    dopo = [i for i in indici if i >= 104]
    return {"conteggi_boccali": conteggi,
            "materiali": {i: t.get("vessels_material") for i, t in tavolo.items()},
            "mai_piu_di_due": all((c or 0) <= 2 for c in conteggi.values()),
            "due_alla_fine": all(conteggi[i] == 2 for i in dopo),
            "tavolo_integro_alla_fine": tavolo[indici[-1]].get("tavolo_integro"),
            "oste_al_primo_fotogramma": controlla_oste(scena, fot[0]),
            "chi_porta_i_boccali": {i: identita_oste(scena, fot[i], i) for i in (70, 88)},
            "somiglianza_sfondo": {i: _somiglianza_sfondo(fot[indici[0]], fot[i]) for i in (70, indici[-1])},
            "camera_ferma": all(_somiglianza_sfondo(fot[indici[0]], fot[i]) > 0.8 for i in (70, indici[-1])),
            "e_sempre_lo_stesso_oste": all(identita_oste(scena, fot[i], i)["e_l_oste"] for i in (70, 88)),
            "fotogrammi": fot}


def ingrandisci(scena, video):
    """SeedVR2 7B a 1920x1080 (taglia prima il 1280x768 di LTX a 1280x720). ~9-10 min."""
    nome = f"{LAVORO}/finale_1080"
    _script(scena, ["ingrandisci.py", _in_input(video), nome, "1080", "taglia"], timeout=3600)
    return {"video": _ultimo(nome, "mp4")}


STRUMENTI = {
    "fotogramma_iniziale": (fotogramma_iniziale, "Genera un'immagine iniziale dalla previz con un seed (12 s). "
                            "'aggiunta' = frase inglese da aggiungere al testo (opzionale).",
                            {"seed": "integer", "aggiunta": "string"}, ["seed"]),
    "controlla_oste": (controlla_oste, "Controlla nell'immagine l'oste nel punto previsto dalla previz: presente, "
                       "dietro il bancone, cosa tiene e di che materiale.", {"immagine": "string"}, ["immagine"]),
    "controlla_tavolo": (controlla_tavolo, "Conta i recipienti in piedi sul tavolo dei marinai e il loro materiale; dice se il tavolo e' integro (candela, mappa, mani).",
                         {"immagine": "string"}, ["immagine"]),
    "scambia_persona": (scambia_persona, "Sostituisce una persona ('oste', 'A', 'B') con quella della scheda dei "
                        "personaggi, solo nella sua zona (~70 s).", {"immagine": "string", "chi": "string",
                                                                    "seed": "integer"}, ["immagine", "chi"]),
    "fotogramma_finale": (fotogramma_finale, "Costruisce il fotogramma finale del clip 1 (due boccali di peltro sul "
                          "tavolo) partendo dall'immagine iniziale approvata.", {"immagine": "string", "seed": "integer"},
                          ["immagine"]),
    "genera_clip": (genera_clip, "Genera il clip 1 (5 s, voce) con guida della previz, scheda e fotogramma finale "
                    "(~4 min). forza_scheda (0.3-1.0, default 1.0): quanto pesa la scheda dei personaggi.",
                    {"immagine": "string", "finale": "string", "seed": "integer", "forza_scheda": "number"},
                    ["immagine", "finale"]),
    "controlla_clip": (controlla_clip, "Controlla un clip fotogramma per fotogramma (boccali, materiale, oste).",
                       {"video": "string"}, ["video"]),
    "ingrandisci": (ingrandisci, "Ingrandisce il clip approvato a 1920x1080 con SeedVR2 (~10 min).",
                    {"video": "string"}, ["video"]),
}


def schemi_ollama():
    """Descrizioni degli strumenti nel formato tools di Ollama (piu' 'consegna', gestito dal ciclo di regia)."""
    tipi = {"integer": {"type": "integer"}, "string": {"type": "string"}, "number": {"type": "number"},
            "array": {"type": "array", "items": {"type": "integer"}}}
    out = [{"type": "function", "function": {"name": n, "description": d, "parameters": {
        "type": "object", "properties": {k: tipi[t] for k, t in p.items()}, "required": r}}}
        for n, (_f, d, p, r) in STRUMENTI.items()]
    out.append({"type": "function", "function": {"name": "consegna", "description":
                "Termina il lavoro consegnando il video finale ingrandito e un breve rapporto in italiano.",
                "parameters": {"type": "object", "properties": {"video": {"type": "string"}, "rapporto": {"type": "string"}},
                               "required": ["video", "rapporto"]}}})
    return out


def esegui(scena, nome, argomenti):
    f = STRUMENTI[nome][0]
    try:
        return f(scena, **argomenti)
    except Exception as e:               # l'errore torna al regista come risultato dello strumento
        return {"errore": f"{type(e).__name__}: {e}"[:800]}
