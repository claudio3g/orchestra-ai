"""
title: Regia Loop
author: claudio3g
version: 1.0.0
description: Ciclo di regia di Orchestra: un modello locale con strumenti (regia_strumenti.py) corregge e produce i clip
             di una scena previz, controllando ogni passo, e consegna il video. Comando /regia del manifold.
"""
import json
import os
import threading
import time
from typing import Iterator, Optional, Union

import sys

import requests
from pydantic import BaseModel

# gli strumenti stanno in video_templates/: il server Pipelines tratta ogni .py di primo livello come una pipeline
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "video_templates"))
import regia_strumenti as rs  # noqa: E402

QUI = os.path.dirname(os.path.abspath(__file__))
STATO = os.path.join(QUI, "regia_loop", "stato.json")          # runtime, ignorato da git
DIARIO = os.path.join(QUI, "regia_loop", "diario.md")
LEZIONI = os.path.join(QUI, "video_templates", "regia_lezioni.md")

ISTRUZIONI = """Sei il regista di Orchestra. Lavori da solo su questo PC: hai strumenti che generano e controllano
immagini e clip di una scena gia' preparata con una previz Blender. Ogni strumento restituisce JSON: leggilo e decidi
il passo successivo. Usa SEMPRE uno strumento per volta. Non inventare nomi di file: usa quelli restituiti dagli
strumenti. Quando il clip ingrandito supera i controlli chiama `consegna`. Se dopo molti tentativi qualcosa resta
imperfetto, consegna comunque il migliore e scrivilo nel rapporto. Rispondi in italiano.

CONOSCENZA DI REGIA:
"""


class Pipeline:
    class Valves(BaseModel):
        ollama_url: str = "http://ai-ollama-session:11434"
        modello_regista: str = "qwen3.5:35b-a3b"
        passi_massimi: int = 60
        ore_massime: float = 4.0
        contesto: int = 32768

    def __init__(self):
        self.name = "Regia Loop"
        self.valves = self.Valves()
        self._lock = threading.Lock()
        self._lavoro: Optional[dict] = self._carica()

    # ── stato ────────────────────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _carica() -> Optional[dict]:
        try:
            with open(STATO) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _salva(self) -> None:
        os.makedirs(os.path.dirname(STATO), exist_ok=True)
        with open(STATO, "w") as f:
            json.dump(self._lavoro, f, ensure_ascii=False, indent=1)

    def _evento(self, testo: str) -> None:
        riga = f"- {time.strftime('%d/%m %H:%M:%S')} {testo}"
        self._lavoro["eventi"].append(riga)
        self._salva()
        with open(DIARIO, "a") as f:
            f.write(riga + "\n")

    # ── ciclo ────────────────────────────────────────────────────────────────────────────────────────────────────
    def _chiedi(self, messaggi: list) -> dict:
        requests.post(f"{rs.COMFY}/free", json={"unload_models": True, "free_memory": True}, timeout=30)
        r = requests.post(f"{self.valves.ollama_url}/api/chat", timeout=900, json={
            "model": self.valves.modello_regista, "messages": messaggi, "tools": rs.schemi_ollama(), "stream": False,
            "think": False, "keep_alive": 0,         # il regista lascia la GPU a ComfyUI dopo ogni decisione
            "options": {"temperature": 0.2, "num_ctx": self.valves.contesto}})
        r.raise_for_status()
        return r.json()["message"]

    def _lavora(self, obiettivo: str) -> None:
        L = self._lavoro
        scena = rs.Scena()
        with open(LEZIONI) as f:
            messaggi = [{"role": "system", "content": ISTRUZIONI + f.read()},
                        {"role": "user", "content": obiettivo}]
        inizio, a_vuoto = time.time(), 0
        try:
            for passo in range(1, self.valves.passi_massimi + 1):
                if L.get("annullato"):
                    raise RuntimeError("annullato dall'utente")
                if time.time() - inizio > self.valves.ore_massime * 3600:
                    raise RuntimeError("tempo massimo superato")
                msg = self._chiedi(messaggi)
                messaggi.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                chiamate = msg.get("tool_calls") or []
                if msg.get("content", "").strip():
                    self._evento(f"regista: {msg['content'].strip()[:400]}")
                if not chiamate:
                    a_vuoto += 1
                    if a_vuoto > 3:
                        raise RuntimeError("il regista non usa piu' gli strumenti")
                    messaggi.append({"role": "user", "content": "Continua: usa uno strumento oppure `consegna`."})
                    continue
                a_vuoto = 0
                for c in chiamate:
                    nome, arg = c["function"]["name"], c["function"].get("arguments") or {}
                    if isinstance(arg, str):
                        arg = json.loads(arg or "{}")
                    if nome == "consegna":
                        L.update(fase="finito", video=arg.get("video"), rapporto=arg.get("rapporto", ""))
                        self._evento(f"CONSEGNA {arg.get('video')}: {arg.get('rapporto', '')[:600]}")
                        return
                    self._evento(f"passo {passo}: {nome} {json.dumps(arg, ensure_ascii=False)[:200]}")
                    t0 = time.time()
                    esito = rs.esegui(scena, nome, arg) if nome in rs.STRUMENTI else {"errore": f"strumento {nome} inesistente"}
                    esito_testo = json.dumps(esito, ensure_ascii=False, default=str)
                    self._evento(f"  -> {round(time.time() - t0)} s {esito_testo[:500]}")
                    messaggi.append({"role": "tool", "tool_name": nome, "content": esito_testo[:4000]})
            raise RuntimeError("passi massimi superati")
        except Exception as e:
            L.update(fase="errore", errore=str(e)[:500])
            self._evento(f"ERRORE: {e}")

    # ── comandi ──────────────────────────────────────────────────────────────────────────────────────────────────
    def _resoconto(self) -> str:
        L = self._lavoro
        if not L:
            return "Nessun lavoro di regia. Usa `/regia <obiettivo>`."
        righe = [f"🎬 **Regia** – fase: **{L['fase']}** (dal {L['inizio']})", f"> {L['obiettivo'][:300]}", ""]
        righe += L["eventi"][-12:]
        if L.get("video"):
            righe += ["", f"🎞️ Video: `ComfyUI/output/{L['video']}`", f"📝 {L.get('rapporto', '')}"]
        if L.get("errore"):
            righe += ["", f"❌ {L['errore']}"]
        return "\n".join(righe)

    def pipe(self, user_message: str, model_id: str, messages: list, body: dict) -> Union[str, Iterator[str]]:
        testo = user_message.strip()
        comando = testo.split()[0].lower() if testo else ""
        if comando in ("", "stato", "status"):
            return self._resoconto()
        if comando in ("annulla", "stop"):
            if self._lavoro and self._lavoro["fase"] == "in corso":
                self._lavoro["annullato"] = True
                self._salva()
                return "⏹️ Annullamento richiesto: il regista si ferma dopo il passo in corso."
            return "Nessun lavoro di regia in corso."
        with self._lock:
            if self._lavoro and self._lavoro["fase"] == "in corso":
                return "⏳ C'e' gia' un lavoro di regia in corso.\n\n" + self._resoconto()
            self._lavoro = {"obiettivo": testo, "fase": "in corso", "inizio": time.strftime("%d/%m/%Y %H:%M"), "eventi": []}
            self._salva()
        threading.Thread(target=self._lavora, args=(testo,), daemon=True).start()
        return "🎬 **Regia avviata.** Il regista lavora da solo con i suoi strumenti; `/regia stato` per seguirlo."
