"""Nodi ComfyUI per cortometraggi a cartone animato: storia -> scene -> clip -> film.

- CortoStoria:    testo della storia -> elenco di scene (una per paragrafo o per riga), numero, durata
- CortoScena:     una scena (dentro il ciclo) -> testo, numero, semi, prefissi dei file
- CortoChiave:    una scena -> l'ultimo fotogramma chiave salvato su disco (anche uno messo a mano)
- CortoPersonaggi: fino a 3 personaggi (P1-P3, un'immagine e un nome ciascuno) -> per ogni scena le immagini
                  di riferimento di chi e' in scena (image1-3 di Qwen-Image-Edit) e il prompt con "Picture N: nome"
- CortoVoci:      voci dei personaggi per le scene parlate (Qwen3-TTS nel container ai-tools-qwentts, GPU a scelta)
- CortoParlato:   una scena parlata -> voce (AUDIO) e numero di fotogrammi per LTX-2.3
- CortoClip:      salva il clip della scena solo se e' del tipo giusto (mute -> Wan, parlate -> LTX);
                  l'ingresso video e' "pigro": per le scene dell'altro tipo il ramo non viene calcolato
- CortoMontaggio: unisce l'ultimo clip di ogni scena (ricodifica a 24 fps) + voci + musica facoltativa

Battute nella storia: righe che iniziano con >   es.  > bimba: Kiri! Ma sono le sette...
Chi e' in scena: [nome, nome] all'inizio del paragrafo; senza etichetta valgono i nomi (o alias) scritti nella
scena e chi ha battute; se non c'e' nessuno, P1.
Le voci si definiscono in CortoVoci:  nome = descrizione della voce   oppure   nome = file.wav | testo del file
I file stanno in output/corto/<progetto>/: chiave_NNN_*.png, voce_NNN.wav, scena_NNN_*.mp4, film_*.mp4.
Per ogni scena vale sempre il file piu' recente: rifare una scena = generarne uno nuovo.
"""
import glob
import json
import math
import os
import re
import subprocess
import tempfile
import wave

import numpy as np
import torch
from PIL import Image, ImageOps

import folder_paths
from comfy_api.latest import Types

VERSION = "1.3.0"
IMMAGINE_TTS = "ai-tools-qwentts:1"  # ai-tools/strumenti/qwentts: Qwen3-TTS in Docker, niente sul venv di ComfyUI
FPS_PARLATO = 24                     # LTX-2.3 lavora a 24 fps; il film finale e' a 24 fps
FRASE_CAMPIONE = "Ciao! Oggi e' proprio una bella giornata. Vieni a giocare con me? Dai, andiamo!"
TIPO = "CORTO_SCENA"


class _Qualsiasi(str):
    """Tipo che si collega a qualunque uscita (serve solo per l'ordine di esecuzione)."""
    def __ne__(self, other):
        return False


QUALSIASI = _Qualsiasi("*")


def _cartella(progetto):
    nome = re.sub(r"[^A-Za-z0-9_-]+", "_", progetto.strip()) or "corto"
    return nome, os.path.join(folder_paths.get_output_directory(), "corto", nome)


def _dividi(storia, modo):
    """-> [(testo della scena, [{"chi", "testo"}, ...])]. Le righe che iniziano con > sono battute della scena."""
    righe = [r.strip() for r in storia.splitlines() if not r.lstrip().startswith("#")]
    blocchi = []
    if modo == "ogni riga":
        for r in righe:
            if r.startswith(">") and blocchi:
                blocchi[-1][1].append(r)
            elif r:
                blocchi.append(([], [r]) if r.startswith(">") else ([r], []))
    else:
        for p in re.split(r"\n\s*\n", "\n".join(righe)):
            t, b = [], []
            for r in p.splitlines():
                if r.strip():
                    (b if r.startswith(">") else t).append(r.strip())
            if t or b:
                blocchi.append((t, b))
    scene = []
    for t, b in blocchi:
        chi_c, luogo = None, None
        if t:
            m = re.match(r"\[([^\]]*)\]\s*", t[0])
            if m:
                dentro, _, luogo = m.group(1).partition("@")   # [chi, chi @ luogo] (1.3.0)
                luogo = luogo.strip().lower() or None
                chi_c = [x.strip().lower() for x in dentro.split(",") if x.strip()] or None
                t = [t[0][m.end():]] + t[1:]
        battute = []
        for r in b:
            m = re.match(r"([^:]{1,40}):\s*(\S.*)", r[1:].strip())
            if not m:
                raise ValueError(f"Battuta senza 'chi:' -> {r}   (scrivi ad es.  > bimba: Ciao Kiri!)")
            battute.append({"chi": m.group(1).strip().lower(), "testo": m.group(2).strip()})
        scene.append((" ".join(" ".join(t).split()), battute, chi_c, luogo))
    return scene


def _stima_parlato(battute):
    """Durata stimata di una scena parlata (solo per la musica: il montaggio la taglia alla fine del video)."""
    return sum(len(b["testo"]) for b in battute) / 11 + 0.5 * len(battute) + 1.0


def _scelte(testo, totale):
    """'tutte' | '3' | '2,5' | '2-4,7' -> insieme di numeri di scena (da 1)."""
    testo = testo.strip().lower()
    if testo in ("", "tutte", "tutto", "all"):
        return set(range(1, totale + 1))
    scelte = set()
    for parte in testo.replace(" ", "").split(","):
        if not parte:
            continue
        if "-" in parte:
            a, b = parte.split("-", 1)
            scelte.update(range(int(a), int(b) + 1))
        else:
            scelte.add(int(parte))
    fuori = sorted(n for n in scelte if n < 1 or n > totale)
    if fuori:
        raise ValueError(f"scene_da_fare: {fuori} fuori da 1-{totale}")
    return scelte


def _ultimo(cartella, radice, estensione):
    file = glob.glob(os.path.join(cartella, f"{radice}_*{estensione}"))
    return max(file, key=os.path.getmtime) if file else None


class CortoStoria:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "storia": ("STRING", {"multiline": True, "default":
                "Il protagonista si sveglia nella sua casetta nel bosco e si stiracchia felice.\n\n"
                "Esce di casa e cammina lungo un sentiero pieno di fiori, salutando gli uccellini.\n\n"
                "Trova una mappa misteriosa sotto un sasso e la guarda stupito.",
                "tooltip": "Una scena per paragrafo (riga vuota tra le scene). Righe che iniziano con # = commenti."}),
            "progetto": ("STRING", {"default": "corto01", "tooltip": "Cartella in output/corto/"}),
            "divisione": (["paragrafi", "ogni riga"], {"default": "paragrafi"}),
            "scene_da_fare": ("STRING", {"default": "tutte", "tooltip": "tutte, oppure ad es. 3  o  2,5  o  2-4"}),
            "seme_base": ("INT", {"default": 1000, "min": 0, "max": 2**31,
                                  "tooltip": "Seme della scena N = seme_base + N. Cambialo per una variante."}),
            "fotogrammi": ("INT", {"default": 81, "min": 5, "max": 241, "step": 4, "tooltip": "Per clip (81 = 5 s a 16 fps)"}),
            "fps": ("INT", {"default": 16, "min": 1, "max": 60}),
        }}

    RETURN_TYPES = (TIPO, "INT", "FLOAT", "STRING")
    RETURN_NAMES = ("scene", "numero_scene", "durata_film_s", "elenco")
    OUTPUT_IS_LIST = (True, False, False, False)
    FUNCTION = "run"
    CATEGORY = "corto"

    def run(self, storia, progetto, divisione, scene_da_fare, seme_base, fotogrammi, fps):
        testi = _dividi(storia, divisione)
        if not testi:
            raise ValueError("La storia e' vuota")
        nome, _ = _cartella(progetto)
        scelte = _scelte(scene_da_fare, len(testi))
        scene, elenco, durata = [], [], 0.0
        for n, (testo, battute, chi_c, luogo) in enumerate(testi, 1):
            segno = "*" if n in scelte else " "
            etichetta = ("[" + (", ".join(chi_c or []) + (" @ " + luogo if luogo else "")).strip() + "] " if chi_c or luogo else "")
            elenco.append(f"{segno} {n:3d}. {'[PARLA] ' if battute else ''}{etichetta}{testo}")
            elenco += [f"         > {b['chi']}: {b['testo']}" for b in battute]
            durata += _stima_parlato(battute) if battute else (fotogrammi - 1) / fps
            if n in scelte:
                scene.append({"numero": n, "testo": testo, "battute": battute, "personaggi": chi_c, "luogo": luogo,
                              "progetto": nome,
                              "seme": seme_base + n, "fotogrammi": fotogrammi, "fps": fps})
        parlate = sum(1 for _, b, _c, _l in testi if b)
        elenco.insert(0, f"progetto {nome}: {len(testi)} scene ({parlate} parlate), {len(scene)} da fare (*), "
                         f"film ~{durata:.1f} s")
        return (scene, len(testi), durata, "\n".join(elenco))


class CortoScena:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"scena": (TIPO,)}}

    RETURN_TYPES = ("STRING", "INT", "INT", "STRING", "STRING", "INT", "FLOAT", "BOOLEAN")
    RETURN_NAMES = ("testo", "numero", "seme", "prefisso_chiave", "prefisso_clip", "fotogrammi", "fps", "parlata")
    FUNCTION = "run"
    CATEGORY = "corto"

    def run(self, scena):
        n, p = scena["numero"], scena["progetto"]
        return (scena["testo"], n, scena["seme"], f"corto/{p}/chiave_{n:03d}", f"corto/{p}/scena_{n:03d}",
                scena["fotogrammi"], float(scena["fps"]), bool(scena.get("battute")))


class CortoChiave:
    """Carica l'ultimo fotogramma chiave della scena (generato o messo a mano in output/corto/<progetto>/)."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"scena": (TIPO,)}}

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("immagine",)
    FUNCTION = "run"
    CATEGORY = "corto"

    @classmethod
    def IS_CHANGED(cls, scena):
        _, cartella = _cartella(scena["progetto"])
        f = _ultimo(cartella, f"chiave_{scena['numero']:03d}", ".png")
        return f"{f}:{os.path.getmtime(f) if f else 0}"

    def run(self, scena):
        _, cartella = _cartella(scena["progetto"])
        f = _ultimo(cartella, f"chiave_{scena['numero']:03d}", ".png")
        if not f:
            raise FileNotFoundError(f"Nessun fotogramma chiave per la scena {scena['numero']} in {cartella}")
        img = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
        return (torch.from_numpy(np.asarray(img, dtype=np.float32) / 255.0)[None],)


# ------------------------------------------------------------------ voci (Qwen3-TTS in Docker)
def _alias(nome):
    """'padroncina, bimba' -> ['padroncina', 'bimba'] (il primo e' il nome usato nel prompt)."""
    return [a.strip() for a in (nome or "").split(",") if a.strip()]


def _scala_kontext(img):
    """Come FluxKontextImageScale: alla risoluzione ~1 MP piu' vicina come proporzioni."""
    from comfy_extras.nodes_flux import PREFERRED_KONTEXT_RESOLUTIONS
    import comfy.utils
    h, w = img.shape[1], img.shape[2]
    _, lw, lh = min((abs(w / h - a / b), a, b) for a, b in PREFERRED_KONTEXT_RESOLUTIONS)
    return comfy.utils.common_upscale(img.movedim(-1, 1), lw, lh, "lanczos", "center").movedim(1, -1)


class CortoPersonaggi:
    """Sceglie per ogni scena le immagini di riferimento dei personaggi presenti (max 3, come Qwen-Image-Edit)."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
                    "scena": (TIPO,),
                    "istruzione": ("STRING", {"forceInput": True}),
                    "p1": ("IMAGE",),
                    "nome_p1": ("STRING", {"default": "protagonista",
                                           "tooltip": "Nome (e alias separati da virgola) come compare nella storia"}),
                },
                "optional": {
                    "p2": ("IMAGE",), "nome_p2": ("STRING", {"default": "", "tooltip": "Vuoto = P2 non usato"}),
                    "p3": ("IMAGE",), "nome_p3": ("STRING", {"default": "", "tooltip": "Vuoto = P3 non usato"}),
                }}

    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("image1", "image2", "image3", "prompt", "in_scena")
    FUNCTION = "run"
    CATEGORY = "corto"

    @staticmethod
    def scegli(scena, nomi):
        """nomi = [alias di P1, di P2, di P3] -> indici (0-2) dei personaggi in scena, nell'ordine P1..P3."""
        attivi = [i for i, a in enumerate(nomi) if a]
        if scena.get("personaggi"):
            scelti = set()
            for x in scena["personaggi"]:
                trovato = [i for i in attivi if x == f"p{i + 1}" or x in (a.lower() for a in nomi[i])]
                if not trovato:
                    validi = ", ".join(f"P{i + 1}={nomi[i][0]}" for i in attivi)
                    raise ValueError(f"Scena {scena['numero']}: personaggio '{x}' sconosciuto ({validi})")
                scelti.update(trovato)
            return sorted(scelti)
        testo = scena["testo"].lower()
        parlano = {b["chi"] for b in scena.get("battute") or []}
        scelti = [i for i in attivi
                  if any(re.search(rf"(?<!\w){re.escape(a.lower())}(?!\w)", testo) or a.lower() in parlano
                         for a in nomi[i])]
        return scelti or [0]

    @staticmethod
    def tavola(scena):
        if not scena.get("luogo"):
            return None
        _, cartella = _cartella(scena["progetto"])
        f = os.path.join(cartella, f"luogo_{re.sub(r'[^a-z0-9_-]+', '_', scena['luogo'])}.png")
        if not os.path.isfile(f):
            return None
        img = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
        return torch.from_numpy(np.asarray(img, dtype=np.float32) / 255.0)[None]

    def run(self, scena, istruzione, p1, nome_p1, p2=None, nome_p2="", p3=None, nome_p3=""):
        immagini = [p1, p2, p3]
        nomi = [_alias(nome_p1) or ["the main character"], _alias(nome_p2) if p2 is not None else [],
                _alias(nome_p3) if p3 is not None else []]
        scelti = self.scegli(scena, nomi)
        uscite = [_scala_kontext(immagini[i]) for i in scelti]
        chi = [nomi[i][0] for i in scelti]
        mappa = " ".join(f"Picture {k}: {c}." for k, c in enumerate(chi, 1))
        # 1.3.0: tavola del set output/corto/<progetto>/luogo_<nome>.png come riferimento in piu' (max 3 immagini)
        tavola = self.tavola(scena)
        if tavola is not None and len(uscite) < 3:
            uscite.append(_scala_kontext(tavola))
            mappa += (f" Picture {len(uscite)}: the setting, use it only for the place, background, furniture and "
                      f"colors; it contains no characters.")
        uscite += [None] * (3 - len(uscite))
        solo = (f" Only {', '.join(chi[:-1]) + ' and ' + chi[-1] if len(chi) > 1 else chi[0]} "
                f"from the reference pictures appear{'s' if len(chi) == 1 else ''} in this frame.")
        prompt = f"{mappa}{solo} {istruzione.strip()} {scena['testo']}"
        return (*uscite, prompt, ", ".join(f"P{i + 1} {nomi[i][0]}" for i in scelti))


def _leggi_voci(testo):
    """'nome = descrizione'  oppure  'nome = file.wav | testo detto nel file' (file in input/)."""
    voci = {}
    for r in testo.splitlines():
        r = r.strip()
        if not r or r.startswith("#"):
            continue
        if "=" not in r:
            raise ValueError(f"Voce senza '=': {r}   (es.  bimba = A sweet 7-year-old girl's voice...)")
        nome, resto = (x.strip() for x in r.split("=", 1))
        if "|" in resto and resto.split("|", 1)[0].strip().lower().endswith((".wav", ".mp3", ".flac")):
            f, frase = (x.strip() for x in resto.split("|", 1))
            percorso = folder_paths.get_annotated_filepath(f)
            if not os.path.isfile(percorso):
                raise FileNotFoundError(f"Campione della voce '{nome}' non trovato: {percorso}")
            voci[nome.lower()] = {"campione": percorso, "testo_campione": frase}
        else:
            voci[nome.lower()] = {"descrizione": resto}
    return voci


def _gpu(testo):
    righe = subprocess.run(["nvidia-smi", "--query-gpu=name,uuid", "--format=csv,noheader"], capture_output=True,
                           text=True, check=True).stdout.splitlines()
    for r in righe:
        nome, uuid = (x.strip() for x in r.rsplit(",", 1))
        if testo.strip().lower() in nome.lower():
            return uuid
    raise ValueError(f"Nessuna GPU con '{testo}' nel nome: {righe}")


def _tts(gpu, cartella, nome_uscita, testo, seme, descrizione=None, campione=None, testo_campione=None):
    """Una battuta con il container (rete spenta, sola lettura, pesi in sola lettura dal secondo disco)."""
    pesi = os.path.realpath(os.path.join(folder_paths.models_dir, "tts"))
    cmd = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
           "--user", f"{os.getuid()}:{os.getgid()}", "--gpus", f"device={gpu}",
           "-v", f"{pesi}:/pesi:ro", "-v", f"{cartella}:/out"]
    if campione:
        cmd += ["-v", f"{os.path.dirname(campione)}:/in:ro"]
    cmd += [IMMAGINE_TTS, "python3", "-I", "/app/voce.py", "--testo", testo, "--uscita", f"/out/{nome_uscita}",
            "--seme", str(seme)]
    cmd += (["--campione", f"/in/{os.path.basename(campione)}", "--testo-campione", testo_campione] if campione
            else ["--descrizione", descrizione])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if r.returncode or not os.path.isfile(os.path.join(cartella, nome_uscita)):
        raise RuntimeError(f"Qwen3-TTS non riuscito ({r.returncode}):\n" + "\n".join((r.stdout + r.stderr).splitlines()[-15:]))
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""


def _firma(dati):
    return json.dumps(dati, sort_keys=True, ensure_ascii=False)


def _gia_fatto(wav, firma):
    j = wav[:-4] + ".json"
    return os.path.isfile(wav) and os.path.isfile(j) and open(j, encoding="utf-8").read() == firma


def _durata_file(f):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f],
                                capture_output=True, text=True, check=True).stdout)


class CortoVoci:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "scene": (TIPO,),
            "voci": ("STRING", {"multiline": True, "default":
                "# nome = descrizione della voce (inglese)   oppure   nome = file.wav | testo detto nel file\n"
                "# Il nome e' quello usato nelle battute della storia:  > nome: testo\n"
                "protagonista = A cheerful young boy's voice, bright, playful and curious, lively intonation.",
                "tooltip": "Con una descrizione si crea prima un campione (voce_<nome>_campione.wav), poi ogni "
                           "battuta clona quel campione: la voce resta la stessa in tutto il film."}),
            "gpu": ("STRING", {"default": "4060", "tooltip": "Parte del nome della GPU per la voce (nvidia-smi)"}),
            "seme": ("INT", {"default": 1, "min": 0, "max": 2**31}),
        }}

    RETURN_TYPES = (TIPO, "STRING")
    RETURN_NAMES = ("scene", "rapporto")
    INPUT_IS_LIST = True
    OUTPUT_IS_LIST = (True, False)
    FUNCTION = "run"
    CATEGORY = "corto"

    def run(self, scene, voci, gpu, seme):
        voci, gpu_nome, seme = voci[0], gpu[0], seme[0]
        profili, rapporto, uuid = _leggi_voci(voci), [], None
        for s in scene:
            if not s.get("battute"):
                continue
            n = s["numero"]
            _, cartella = _cartella(s["progetto"])
            os.makedirs(cartella, exist_ok=True)
            mancanti = sorted({b["chi"] for b in s["battute"]} - set(profili))
            if mancanti:
                raise ValueError(f"Scena {n}: voci non definite in CortoVoci: {mancanti}")
            # campioni: dal file dato, oppure creato una volta dalla descrizione
            campioni = {}
            for chi in {b["chi"] for b in s["battute"]}:
                p = profili[chi]
                if "campione" in p:
                    campioni[chi] = (p["campione"], p["testo_campione"], _firma([p, os.path.getmtime(p["campione"])]))
                    continue
                nome_c = f"voce_{re.sub(r'[^a-z0-9_-]+', '_', chi)}_campione.wav"
                wav_c, firma_c = os.path.join(cartella, nome_c), _firma([p, FRASE_CAMPIONE, seme])
                if not _gia_fatto(wav_c, firma_c):
                    uuid = uuid or _gpu(gpu_nome)
                    rapporto.append(f"campione {chi}: " + _tts(uuid, cartella, nome_c, FRASE_CAMPIONE, seme,
                                                                descrizione=p["descrizione"]))
                    open(wav_c[:-4] + ".json", "w", encoding="utf-8").write(firma_c)
                campioni[chi] = (wav_c, FRASE_CAMPIONE, firma_c)
            wav = os.path.join(cartella, f"voce_{n:03d}.wav")
            firma = _firma([s["battute"], {c: v[2] for c, v in campioni.items()}, seme, "loudnorm-16"])
            if _gia_fatto(wav, firma):
                rapporto.append(f"scena {n}: voce gia' fatta ({_durata_file(wav):.2f} s)")
                continue
            uuid = uuid or _gpu(gpu_nome)
            with tempfile.TemporaryDirectory(dir=cartella) as tmp:
                pezzi = []
                for i, b in enumerate(s["battute"]):
                    camp, frase, _ = campioni[b["chi"]]
                    rapporto.append(f"scena {n} {b['chi']}: " + _tts(uuid, tmp, f"b{i}.wav", b["testo"], seme,
                                                                    campione=camp, testo_campione=frase))
                    pezzi.append(os.path.join(tmp, f"b{i}.wav"))
                # 0,15 s prima, 0,4 s tra le battute, 0,5 s dopo; 48 kHz stereo come l'audio di LTX;
                # volume normalizzato a -16 LUFS (Qwen3-TTS esce piano, ~-26 dB: sotto la musica non si capirebbe)
                ingressi, filtri = [], []
                for i, p in enumerate(pezzi):
                    ingressi += ["-i", p]
                    pausa = 150 if i == 0 else 400
                    filtri.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={pausa}:all=1[p{i}]")
                catena = "".join(f"[p{i}]" for i in range(len(pezzi)))
                subprocess.run(["ffmpeg", "-v", "error", "-y", *ingressi, "-filter_complex",
                                ";".join(filtri) + f";{catena}concat=n={len(pezzi)}:v=0:a=1,"
                                f"loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,apad=pad_dur=0.5[a]",
                                "-map", "[a]", "-c:a", "pcm_s16le", wav], check=True)
            open(wav[:-4] + ".json", "w", encoding="utf-8").write(firma)
            rapporto.append(f"scena {n}: voce_{n:03d}.wav {_durata_file(wav):.2f} s")
        return (scene, "\n".join(rapporto) or "nessuna scena parlata tra quelle da fare")


class CortoParlato:
    """Scena parlata -> voce (AUDIO), fotogrammi per LTX (8k+1 a 24 fps), testo per il prompt con le battute."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"scena": (TIPO,)}}

    RETURN_TYPES = ("AUDIO", "INT", "FLOAT", "STRING")
    RETURN_NAMES = ("voce", "fotogrammi", "durata_s", "testo")
    FUNCTION = "run"
    CATEGORY = "corto"

    @classmethod
    def IS_CHANGED(cls, scena):
        _, cartella = _cartella(scena["progetto"])
        f = os.path.join(cartella, f"voce_{scena['numero']:03d}.wav")
        return f"{f}:{os.path.getmtime(f) if os.path.isfile(f) else 0}"

    def run(self, scena):
        _, cartella = _cartella(scena["progetto"])
        f = os.path.join(cartella, f"voce_{scena['numero']:03d}.wav")
        if not os.path.isfile(f):
            raise FileNotFoundError(f"Manca la voce della scena {scena['numero']}: {f} (esegui CortoVoci)")
        with wave.open(f) as w:
            sr, canali = w.getframerate(), w.getnchannels()
            onda = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        onda = onda.reshape(-1, canali).T
        fotogrammi = 8 * math.ceil((math.ceil(onda.shape[1] / sr * FPS_PARLATO) - 1) / 8) + 1
        lunghezza = round(fotogrammi / FPS_PARLATO * sr)  # audio lungo esattamente quanto il video
        onda = np.pad(onda, ((0, 0), (0, max(0, lunghezza - onda.shape[1]))))[:, :lunghezza]
        testo = scena["testo"] + " " + " ".join(
            f'{b["chi"]} speaks, lips clearly moving in sync with the voice, saying: "{b["testo"]}"'
            for b in scena["battute"])
        audio = {"waveform": torch.from_numpy(np.ascontiguousarray(onda))[None], "sample_rate": sr}
        return (audio, fotogrammi, fotogrammi / FPS_PARLATO, testo)


class CortoClip:
    """Salva il clip della scena (scena_NNN_xxxxx_.mp4) solo per le scene del tipo scelto.
    L'ingresso video e' pigro: per le altre scene tutto il ramo che lo produce non viene eseguito."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"scena": (TIPO,), "quali": (["mute", "parlate"],)},
                "optional": {"video": ("VIDEO", {"lazy": True})}}

    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("numero",)
    OUTPUT_NODE = True
    FUNCTION = "run"
    CATEGORY = "corto"

    @staticmethod
    def _tocca(scena, quali):
        return bool(scena.get("battute")) == (quali == "parlate")

    def check_lazy_status(self, scena, quali, video=None):
        return ["video"] if self._tocca(scena, quali) and video is None else []

    def run(self, scena, quali, video=None):
        n = scena["numero"]
        if not self._tocca(scena, quali):
            return {"ui": {"text": [f"scena {n}: non e' {quali[:-1]}a, saltata"]}, "result": (n,)}
        _, cartella = _cartella(scena["progetto"])
        os.makedirs(cartella, exist_ok=True)
        k = 1
        while glob.glob(os.path.join(cartella, f"scena_{n:03d}_{k:05d}_.*")):
            k += 1
        f = os.path.join(cartella, f"scena_{n:03d}_{k:05d}_.mp4")
        video.save_to(f, format=Types.VideoContainer.MP4, codec=Types.VideoCodec.AUTO)
        rel = os.path.relpath(f, folder_paths.get_output_directory())
        return {"ui": {"images": [{"filename": os.path.basename(rel), "subfolder": os.path.dirname(rel),
                                   "type": "output"}], "animated": [True]}, "result": (n,)}


class CortoMontaggio:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "progetto": ("STRING", {"default": "corto01"}),
            "numero_scene": ("INT", {"default": 3, "min": 1, "max": 999}),
        }, "optional": {
            "attendi": (QUALSIASI, {"tooltip": "Collega l'uscita del ciclo: il montaggio parte dopo i clip"}),
            "musica": ("AUDIO",),
            "volume_musica": ("FLOAT", {"default": 0.8, "min": 0.0, "max": 2.0, "step": 0.05}),
        }}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("file_film", "rapporto")
    INPUT_IS_LIST = True  # 'attendi' arriva come elenco (uno per scena): il montaggio si fa una volta sola
    OUTPUT_NODE = True
    FUNCTION = "run"
    CATEGORY = "corto"

    @classmethod
    def IS_CHANGED(cls, **kw):
        return float("nan")  # rifa' sempre il montaggio: i clip su disco possono essere cambiati

    def run(self, progetto, numero_scene, attendi=None, musica=None, volume_musica=None):
        progetto, numero_scene = progetto[0], numero_scene[0]
        musica = musica[0] if musica else None
        volume_musica = volume_musica[0] if volume_musica else 0.8
        nome, cartella = _cartella(progetto)
        clip, mancano = [], []
        for n in range(1, numero_scene + 1):
            f = _ultimo(cartella, f"scena_{n:03d}", ".mp4")
            (clip.append(f) if f else mancano.append(n))
        if mancano:
            raise FileNotFoundError(f"Mancano i clip delle scene {mancano} in {cartella}")
        indice = 1
        while os.path.exists(os.path.join(cartella, f"film_{indice:03d}.mp4")):
            indice += 1
        uscita = os.path.join(cartella, f"film_{indice:03d}.mp4")
        info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                               "-of", "csv=p=0", clip[0]], capture_output=True, text=True, check=True).stdout
        W, H = (int(x) for x in info.strip().split(",")[:2])
        parlate = 0
        with tempfile.TemporaryDirectory() as tmp:
            # 1) ogni clip -> stesso formato (24 fps, dimensione del primo clip, audio 48 kHz stereo:
            #    la voce dei clip parlati, silenzio per quelli muti)
            pezzi = []
            for i, c in enumerate(clip):
                ha_audio = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                                                "stream=index", "-of", "csv=p=0", c],
                                               capture_output=True, text=True).stdout.strip())
                parlate += ha_audio
                d = _durata_file(c)
                p = os.path.join(tmp, f"p{i:03d}.mkv")
                if ha_audio:
                    ingressi = ["-i", c, "-map", "0:v:0", "-map", "0:a:0"]
                else:
                    ingressi = ["-i", c, "-f", "lavfi", "-t", f"{d:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
                                "-map", "0:v:0", "-map", "1:a"]
                subprocess.run(["ffmpeg", "-v", "error", "-y", *ingressi,
                                "-vf", f"fps={FPS_PARLATO},scale={W}:{H}:force_original_aspect_ratio=decrease,"
                                       f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1",
                                "-af", f"aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{d:.3f}",
                                "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
                                "-c:a", "pcm_s16le", "-t", f"{d:.3f}", p], check=True)
                pezzi.append(p)
            elenco = os.path.join(tmp, "elenco.txt")
            with open(elenco, "w") as fh:
                fh.writelines(f"file '{c}'\n" for c in pezzi)
            unito = os.path.join(tmp, "unito.mkv")
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", elenco,
                            "-c", "copy", unito], check=True)
            durata_video = _durata_file(unito)
            dissolvenza = f"afade=t=out:st={max(0.0, durata_video - 2):.2f}:d=2"
            if musica is None:
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", unito, "-map", "0:v", "-map", "0:a",
                                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", uscita], check=True)
            else:
                wav = os.path.join(tmp, "musica.wav")
                onda = musica["waveform"][0].float().cpu().numpy()  # [canali, campioni]
                onda = np.clip(onda.T * volume_musica, -1, 1)
                with wave.open(wav, "wb") as w:
                    w.setnchannels(onda.shape[1])
                    w.setsampwidth(2)
                    w.setframerate(int(musica["sample_rate"]))
                    w.writeframes((onda * 32767).astype("<i2").tobytes())
                # musica piu' corta (ACE-Step a volte smette prima): silenzio fino alla fine; piu' lunga: tagliata;
                # quando parla qualcuno la musica si abbassa (sidechain sulle voci); dissolvenza negli ultimi 2 s
                filtro = ("[1:a]aresample=48000,aformat=channel_layouts=stereo,apad[m];[0:a]asplit=2[v1][v2];"
                          "[m][v1]sidechaincompress=threshold=0.02:ratio=8:attack=30:release=500[md];"
                          f"[v2][md]amix=inputs=2:duration=first:normalize=0,{dissolvenza}[a]")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", unito, "-i", wav, "-filter_complex", filtro,
                                "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                                "-t", f"{durata_video:.3f}", uscita], check=True)
        durata = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 uscita], capture_output=True, text=True).stdout.strip()
        rapporto = f"{uscita}\n{len(clip)} clip ({parlate} parlati), {durata} s" + \
            (", con musica" if musica is not None else "") + \
            "\n" + "\n".join(os.path.basename(c) for c in clip)
        rel = os.path.relpath(uscita, folder_paths.get_output_directory())
        return {"ui": {"images": [{"filename": os.path.basename(rel), "subfolder": os.path.dirname(rel),
                                   "type": "output"}], "animated": [True], "text": [rapporto]},
                "result": (uscita, rapporto)}


NODE_CLASS_MAPPINGS = {
    "CortoStoria": CortoStoria,
    "CortoScena": CortoScena,
    "CortoChiave": CortoChiave,
    "CortoPersonaggi": CortoPersonaggi,
    "CortoVoci": CortoVoci,
    "CortoParlato": CortoParlato,
    "CortoClip": CortoClip,
    "CortoMontaggio": CortoMontaggio,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "CortoStoria": "Corto: storia -> scene",
    "CortoScena": "Corto: scena",
    "CortoChiave": "Corto: fotogramma chiave",
    "CortoPersonaggi": "Corto: personaggi in scena (P1-P3)",
    "CortoVoci": "Corto: voci dei personaggi (Qwen3-TTS)",
    "CortoParlato": "Corto: scena parlata (voce)",
    "CortoClip": "Corto: salva clip (mute / parlate)",
    "CortoMontaggio": "Corto: montaggio film",
}
