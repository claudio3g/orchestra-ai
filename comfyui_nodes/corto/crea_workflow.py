#!/usr/bin/env python3
"""Genera il flusso ComfyUI "cortometraggio a cartone" in due formati:

  cortometraggio_cartone.json      -> per l'interfaccia (Workflow > Apri, o trascinalo nella pagina)
  cortometraggio_cartone_api.json  -> per l'API (/prompt), usato da prova_api.py

Uso:  python3 crea_workflow.py [--url http://127.0.0.1:8188] [--uscita CARTELLA]
Serve ComfyUI acceso (legge /object_info per tipi e ordine dei widget).
Il flusso si cambia QUI e si rigenera; le modifiche fatte a mano nell'interfaccia vanno salvate con un altro nome.
"""
import argparse
import json
import os
import urllib.request

QUI = os.path.dirname(os.path.abspath(__file__))

ISTRUZIONE_CHIAVE = (
    "Create a new frame of a 2D cartoon animated short film. Keep every character exactly as in its reference "
    "picture: same face, eyes, fur, colours, clothes and accessories, same proportions, same drawing style. "
    "Wide 16:9 shot with a complete detailed cartoon background, clean bold outlines, flat cel shading, "
    "soft pastel colours. Scene:")
STILE_VIDEO = (
    "2D cartoon animation, smooth and expressive character animation, consistent character design, "
    "clean bold outlines, flat cel shading, soft pastel colours, gentle camera movement.")
STORIA = (
    "# Una scena per paragrafo (riga vuota tra le scene). Le righe con # sono commenti.\n"
    "# I personaggi sono quelli delle immagini P1-P3: chiamali sempre con il loro nome.\n"
    "# Chi e' in scena: lo trova dai nomi scritti, oppure [nome, nome] all'inizio del paragrafo.\n\n"
    "Il volpacchiotto si sveglia nella sua tana nel bosco, sbadiglia e si stiracchia felice alla luce del mattino.\n\n"
    "Il volpacchiotto cammina allegro lungo un sentiero pieno di fiori, saluta con la zampa gli uccellini sugli alberi.\n\n"
    "Il volpacchiotto trova una vecchia mappa sotto un sasso, la apre e la guarda con gli occhi spalancati per lo stupore.\n\n"
    "# Scena parlata: le righe con > sono battute (nome della voce: testo). Si anima con LTX-2.3 sulla voce.\n"
    "Primo piano del volpacchiotto che tiene la mappa tra le zampe e parla emozionato guardando verso di noi.\n"
    "> volpacchiotto: Una mappa del tesoro! Chissa' dove porta... Andiamo a scoprirlo!")
VOCI = ("# nome = descrizione della voce (inglese)   oppure   nome = file.wav | testo detto nel file (in input/)\n"
        "# Il nome e' quello delle battute nella storia:  > nome: testo\n"
        "volpacchiotto = A cheerful young boy's voice, bright, playful and curious, lively and expressive intonation.")
NEG_LTX = "blurry, distorted face, deformed mouth, extra limbs, photorealistic, 3d render, text, subtitles, watermark, flicker"
MUSICA = ("Playful whimsical orchestral music for a children's cartoon, pizzicato strings, glockenspiel, "
          "clarinet, light percussion, cheerful and adventurous. Instrumental only, no vocals.")

# Gruppi dell'interfaccia: (titolo, colore, x, y, larghezza, altezza)
GRUPPI = {
    "p":    ("0. PERSONAGGI: P1 protagonista, P2 e P3 facoltativi (modifica qui)", "#3f789e", -1120, -40, 1100, 1170),
    "in":   ("1. STORIA E VOCI (modifica qui)", "#3f789e", 0, -40, 1310, 1170),
    "mq":   ("Modelli fotogramma chiave: Qwen-Image-Edit 2511 (non toccare)", "#444444", 0, 1135, 1310, 655),
    "a":    ("2. FOTOGRAMMI CHIAVE: un'immagine per scena con i personaggi", "#8A8", 1330, -40, 1920, 1170),
    "mw":   ("Modelli animazione: Wan 2.2 14B i2v + Lightning 4 passi (non toccare)", "#444444", 1330, 1135, 1920, 655),
    "b":    ("3. SCENE MUTE: un clip Wan 2.2 dal fotogramma chiave", "#a1309b", 3290, -40, 1920, 1170),
    "m":    ("5. MUSICA ACE-Step 1.5 (facoltativa: Ctrl+B sul gruppo per saltarla)", "#b58b2a", 3290, 1135, 1920, 655),
    "c":    ("4. SCENE PARLATE: LTX-2.3 muove le labbra sulla voce", "#2a8b8b", 5250, -40, 2240, 1170),
    "ml":   ("Modelli scene parlate: LTX-2.3 22B distilled GGUF Q5 (non toccare)", "#444444", 5250, 1135, 2240, 655),
    "f":    ("6. MONTAGGIO DEL FILM", "#88A", 7530, -40, 760, 1170),
}
GIU = 300  # i gruppi dei modelli stanno 300 px piu' in basso rispetto alla versione 1.0

NOTA = """## Cortometraggio a cartone (Qwen-Image-Edit + Wan 2.2 + LTX-2.3 + Qwen3-TTS, tutto locale)

**Come si usa**
1. Gruppo 0, *P1 P2 P3*: le immagini dei personaggi (figura intera, sfondo semplice) e i loro nomi.
   P2 e P3 sono facoltativi: con il nome vuoto non si usano.
2. *Corto: storia -> scene*: una scena per paragrafo (riga vuota tra le scene), in italiano o inglese.
   Descrivi **cosa si vede e cosa fa** il protagonista; chiamalo sempre allo stesso modo.
3. *progetto*: nome della cartella in `output/corto/<progetto>/`.
4. **Battute**: nella scena, righe `> nome: testo`. *Corto: voci* definisce le voci
   (`nome = descrizione` oppure `nome = file.wav | testo del file`). Le scene parlate si animano con LTX-2.3
   sulla voce (labbra a tempo), le altre con Wan 2.2. Voci nel container `ai-tools-qwentts` (GPU 4060).
5. **Esegui** (Run). Voci, fotogrammi chiave, clip muti, clip parlati, musica, film.

**Rifare una scena**: `scene_da_fare` = `3` (o `2,5`, `2-4`), cambia `seme_base` per una variante, Esegui.
Il montaggio prende sempre il file piu' recente di ogni scena.
**Senza musica**: seleziona il gruppo 5 e Ctrl+B (bypass).

**Tempi (RTX 3090 a 220 W)**: 3 scene da 5 s = ~17 min in tutto
(fotogramma chiave ~50 s, clip ~4 min 20 s, primo caricamento modelli ~1 min, musica e montaggio pochi secondi).
Scena parlata da ~6 s: voce ~15 s, clip LTX ~3 min.
**File** in `output/corto/<progetto>/`: `chiave_NNN_*.png`, `voce_NNN.wav`, `scena_NNN_*.mp4`, `film_NNN.mp4`.
"""


def leggi_object_info(url):
    return json.load(urllib.request.urlopen(url + "/object_info"))


class Grafo:
    def __init__(self):
        self.nodi = {}   # id -> dict(tipo, ingressi, gruppo, pos, titolo, dim)

    def n(self, nid, tipo, gruppo, pos, titolo=None, dim=None, **ingressi):
        if gruppo in ("mq", "mw", "m", "ml"):
            pos = (pos[0], pos[1] + GIU)
        self.nodi[str(nid)] = dict(tipo=tipo, ingressi=ingressi, gruppo=gruppo, pos=pos, titolo=titolo, dim=dim)
        return str(nid)


def L(nid, uscita=0):
    return ("link", str(nid), uscita)


NOTA_PERSONAGGI = """### Personaggi (fino a 3, come le immagini di riferimento di Qwen-Image-Edit)
- **P1** e' il protagonista (obbligatorio). **P2**, **P3**: scrivi un nome per usarli; con il nome vuoto sono ignorati
  (l'immagine caricata non conta).
- **Nome**: come lo scrivi nella storia. Alias separati da virgola, es. `padroncina, bimba`: il primo va nel prompt,
  gli altri servono a riconoscerlo (anche come nome della voce nelle battute `> bimba: ...`).
- **Chi e' in scena**: per ogni scena il nodo passa a Qwen solo le immagini dei personaggi nominati nel testo
  o che hanno battute; se non ne trova nessuno usa P1. Per sceglierli a mano: `[Kiri, padroncina]` o `[P1,P3]`
  all'inizio del paragrafo. Meno personaggi = piu' somiglianti.
- Immagini: figura intera, sfondo semplice, stesso stile disegnato. Un personaggio nato in un fotogramma chiave
  si puo' ricavare con Qwen-Image-Edit ("draw only the girl ... full body, white background").
"""

VARIANTI = {
    "base": dict(nome_file="cortometraggio_cartone", p1="corto_volpe_protagonista.png", nome_p1="volpacchiotto",
                 p2="corto_volpe_protagonista.png", nome_p2="", p3="corto_volpe_protagonista.png", nome_p3="",
                 progetto="volpe01", storia=STORIA, voci=VOCI),
    "kiri": dict(nome_file="cortometraggio_cartone_kiri_parlato", p1="kirikiri002.png", nome_p1="Kiri",
                 p2="corto_kiri_padroncina.png", nome_p2="padroncina, bimba", p3="kirikiri002.png", nome_p3="",
                 progetto="kiri03", storia=None, voci=(
                     "# nome = descrizione della voce (inglese)   oppure   nome = file.wav | testo detto nel file (in input/)\n"
                     "bimba = corto_bimba_voce.wav | Kiri! Sono le sette, lasciami dormire ancora un pochino... "
                     "va bene, va bene, giochiamo!")),
}
STORIA_KIRI = os.path.join(QUI, "storia_kiri.txt")


def costruisci(variante="base"):
    g = Grafo()
    # ---- 1. ingressi
    v = VARIANTI[variante]
    for nid, nn, x, img, nome, aiuto in ((10, 4, -1100, v["p1"], v["nome_p1"], "protagonista"),
                                         (7, 5, -740, v["p2"], v["nome_p2"], "vuoto = non usato"),
                                         (8, 6, -380, v["p3"], v["nome_p3"], "vuoto = non usato")):
        k = {10: 1, 7: 2, 8: 3}[nid]
        g.n(nid, "LoadImage", "p", (x, 50), f"P{k}: immagine", (340, 520), image=img, upload="image")
        g.n(nn, "PrimitiveString", "p", (x, 600), f"P{k}: nome ({aiuto}; alias con la virgola)", (340, 80), value=nome)
    g.n(9, "MarkdownNote", "p", (-1100, 720), None, (1060, 380), text=NOTA_PERSONAGGI)
    g.n(14, "PrimitiveString", "in", (20, 50), "PROGETTO (cartella in output/corto/)", (330, 80), value=v["progetto"])
    g.n(11, "CortoStoria", "in", (370, 50), "STORIA: una scena per paragrafo", (500, 600),
        storia=v["storia"], progetto=L(14), divisione="paragrafi", scene_da_fare="tutte", seme_base=1000,
        fotogrammi=81, fps=16)
    g.n(13, "PreviewAny", "in", (890, 50), "Scene trovate (* = da fare)", (380, 300), source=L(11, 3))
    g.n(15, "PrimitiveStringMultiline", "in", (890, 380), "ISTRUZIONE fotogramma chiave (inglese)", (380, 190),
        value=ISTRUZIONE_CHIAVE)
    g.n(16, "PrimitiveStringMultiline", "in", (890, 600), "STILE del video (inglese)", (380, 190), value=STILE_VIDEO)
    g.n(17, "MarkdownNote", "in", (20, 170), None, (330, 940), text=NOTA)
    g.n(12, "CortoVoci", "in", (370, 690), "VOCI dei personaggi (Qwen3-TTS, container)", (500, 420),
        scene=L(11, 0), voci=v["voci"], gpu="4060", seme=1)
    g.n(19, "PreviewAny", "in", (890, 830), "Voci create", (380, 280), source=L(12, 1))

    # ---- modelli Qwen-Image-Edit (come ai-tools/sandbox/casting/viste.py)
    g.n(20, "UnetLoaderGGUF", "mq", (20, 900), None, (380, 60), unet_name="Qwen-Image-Edit/qwen-image-edit-2511-Q5_K_M.gguf")
    g.n(21, "CLIPLoader", "mq", (20, 1000), None, (380, 110), clip_name="qwen_2.5_vl_7b_fp8_scaled.safetensors",
        type="qwen_image", device="default")
    g.n(22, "VAELoader", "mq", (20, 1150), None, (380, 60), vae_name="qwen_image_vae.safetensors")
    g.n(23, "ModelComputeDtype", "mq", (430, 900), "bf16 (fp16 = immagine nera)", (280, 60), model=L(20), dtype="bf16")
    g.n(24, "ModelSamplingAuraFlow", "mq", (430, 1000), None, (280, 60), model=L(23), shift=3.1)
    g.n(25, "CFGNorm", "mq", (430, 1120), None, (280, 60), model=L(24), strength=1.0)
    g.n(26, "LoraLoaderModelOnly", "mq", (740, 900), None, (520, 90), model=L(25),
        lora_name="Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors", strength_model=1.0)
    g.n(27, "FluxKontextImageScale", "mq", (740, 1030), None, (260, 50), image=L(10))
    g.n(28, "TextEncodeQwenImageEditPlus", "mq", (740, 1110), "negativo (vuoto)", (260, 120),
        clip=L(21), vae=L(22), image1=L(27), prompt="")
    g.n(29, "FluxKontextMultiReferenceLatentMethod", "mq", (430, 1260), None, (280, 60),
        conditioning=L(28), reference_latents_method="index_timestep_zero")
    g.n(18, "EmptySD3LatentImage", "mq", (1020, 1140), "dimensione fotogramma chiave", (250, 110),
        width=1280, height=720, batch_size=1)

    # ---- 2. ciclo A: fotogrammi chiave
    g.n(30, "StartLoop", "a", (1350, 50), "Ciclo scene: fotogrammi chiave", (260, 160), mode="List", **{"mode.list": L(12, 0)},
        cache_iterations=False)
    g.n(31, "CortoScena", "a", (1640, 50), None, (260, 190), scena=L(30, 3))
    g.n(32, "CortoPersonaggi", "a", (1930, 50), "personaggi in scena -> image1-3 + prompt", (300, 300),
        scena=L(30, 3), istruzione=L(15), p1=L(10), nome_p1=L(4), p2=L(7), nome_p2=L(5), p3=L(8), nome_p3=L(6))
    g.n(33, "TextEncodeQwenImageEditPlus", "a", (2260, 50), None, (280, 160),
        clip=L(21), vae=L(22), image1=L(32, 0), image2=L(32, 1), image3=L(32, 2), prompt=L(32, 3))
    g.n(34, "FluxKontextMultiReferenceLatentMethod", "a", (2260, 260), None, (280, 60),
        conditioning=L(33), reference_latents_method="index_timestep_zero")
    g.n(35, "KSampler", "a", (2570, 50), None, (300, 270), model=L(26), positive=L(34), negative=L(29),
        latent_image=L(18), seed=L(31, 2), steps=8, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    g.n(36, "VAEDecode", "a", (2570, 360), None, (200, 50), samples=L(35), vae=L(22))
    g.n(37, "SaveImage", "a", (2900, 50), "fotogramma chiave salvato", (330, 380), images=L(36), filename_prefix=L(31, 3))
    g.n(38, "EndLoop", "a", (2900, 480), "fine ciclo A (elenco scene)", (300, 100), output_value=L(30, 3),
        **{"terminations.termination0": L(37)}, accumulate=True)

    # ---- modelli Wan 2.2 14B i2v + Lightning
    g.n(50, "UNETLoader", "mw", (1350, 900), None, (420, 80), unet_name="Wan2.2/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
        weight_dtype="default")
    g.n(51, "UNETLoader", "mw", (1350, 1020), None, (420, 80), unet_name="Wan2.2/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
        weight_dtype="default")
    g.n(52, "LoraLoaderModelOnly", "mw", (1800, 900), None, (460, 80), model=L(50),
        lora_name="wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", strength_model=1.0)
    g.n(53, "LoraLoaderModelOnly", "mw", (1800, 1020), None, (460, 80), model=L(51),
        lora_name="wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", strength_model=1.0)
    g.n(54, "ModelSamplingSD3", "mw", (2290, 900), None, (220, 60), model=L(52), shift=5.0)
    g.n(55, "ModelSamplingSD3", "mw", (2290, 1020), None, (220, 60), model=L(53), shift=5.0)
    g.n(56, "CLIPLoader", "mw", (1350, 1140), None, (420, 110), clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        type="wan", device="default")
    g.n(57, "VAELoader", "mw", (1800, 1140), None, (300, 60), vae_name="wan_2.1_vae.safetensors")
    g.n(58, "CLIPTextEncode", "mw", (2540, 900), "negativo (ignorato con cfg 1)", (300, 100), clip=L(56), text="")

    # ---- 3. ciclo B: animazione
    g.n(60, "StartLoop", "b", (3310, 50), "Ciclo scene: animazione", (260, 160), mode="List", **{"mode.list": L(38)},
        cache_iterations=False)
    g.n(61, "CortoScena", "b", (3600, 50), None, (260, 190), scena=L(60, 3))
    g.n(62, "CortoChiave", "b", (3600, 290), None, (260, 50), scena=L(60, 3))
    g.n(63, "StringConcatenate", "b", (3890, 50), "prompt video", (300, 140), string_a=L(16), string_b=L(61, 0),
        delimiter=" ")
    g.n(64, "CLIPTextEncode", "b", (3890, 260), None, (300, 100), clip=L(56), text=L(63))
    g.n(65, "WanImageToVideo", "b", (3890, 420), "dimensione e durata del clip", (300, 210), positive=L(64),
        negative=L(58), vae=L(57), start_image=L(62), width=1024, height=576, length=L(61, 5), batch_size=1)
    g.n(66, "KSamplerAdvanced", "b", (4220, 50), "passi 0-2 (high noise)", (300, 330), model=L(54), positive=L(65, 0),
        negative=L(65, 1), latent_image=L(65, 2), add_noise="enable", noise_seed=L(61, 2), steps=4, cfg=1.0,
        sampler_name="euler", scheduler="simple", start_at_step=0, end_at_step=2, return_with_leftover_noise="enable")
    g.n(67, "KSamplerAdvanced", "b", (4220, 420), "passi 2-4 (low noise)", (300, 330), model=L(55), positive=L(65, 0),
        negative=L(65, 1), latent_image=L(66), add_noise="disable", noise_seed=0, steps=4, cfg=1.0,
        sampler_name="euler", scheduler="simple", start_at_step=2, end_at_step=10000, return_with_leftover_noise="disable")
    g.n(68, "VAEDecode", "b", (4550, 50), None, (200, 50), samples=L(67), vae=L(57))
    g.n(69, "CreateVideo", "b", (4550, 140), None, (220, 80), images=L(68), fps=L(61, 6))
    g.n(70, "CortoClip", "b", (4790, 50), "clip della scena (solo scene mute)", (400, 450), scena=L(60, 3),
        quali="mute", video=L(69))
    g.n(71, "EndLoop", "b", (4790, 560), "fine ciclo B (elenco scene)", (300, 100), output_value=L(60, 3),
        **{"terminations.termination0": L(70)}, accumulate=True)

    # ---- 4. musica (come ai-tools/sandbox/regia/scena/musica.py)
    g.n(80, "UNETLoader", "m", (3310, 900), None, (360, 80), unet_name="acestep_v1.5_turbo.safetensors", weight_dtype="default")
    g.n(81, "DualCLIPLoader", "m", (3310, 1020), None, (360, 130), clip_name1="qwen_0.6b_ace15.safetensors",
        clip_name2="qwen_1.7b_ace15.safetensors", type="ace", device="default")
    g.n(82, "VAELoader", "m", (3310, 1190), None, (360, 60), vae_name="ace_1.5_vae.safetensors")
    g.n(83, "ModelSamplingAuraFlow", "m", (3700, 900), None, (240, 60), model=L(80), shift=3.0)
    g.n(84, "TextEncodeAceStepAudio1.5", "m", (3700, 1020), "MUSICA: descrizione", (480, 360), clip=L(81),
        tags=MUSICA, lyrics="[Instrumental]", seed=7, bpm=100, duration=L(11, 2), timesignature="4", language="en",
        keyscale="C major", generate_audio_codes=True, cfg_scale=2.0, temperature=0.4, top_p=0.9, top_k=0, min_p=0.0)
    g.n(85, "ConditioningZeroOut", "m", (4210, 900), None, (220, 30), conditioning=L(84))
    g.n(86, "EmptyAceStep1.5LatentAudio", "m", (4210, 980), None, (260, 80), seconds=L(11, 2), batch_size=1)
    g.n(87, "KSampler", "m", (4500, 900), None, (300, 270), model=L(83), positive=L(84), negative=L(85),
        latent_image=L(86), seed=7, steps=8, cfg=1.0, sampler_name="euler", scheduler="simple", denoise=1.0)
    g.n(88, "VAEDecodeAudio", "m", (4830, 900), None, (200, 50), samples=L(87), vae=L(82))

    # ---- modelli LTX-2.3 (come ai-tools/sandbox/regia/scena/genera_clip.py)
    g.n(140, "UnetLoaderGGUF", "ml", (5270, 900), None, (440, 60), unet_name="LTX-2.3/ltx-2.3-22b-distilled-1.1-Q5_K_M.gguf")
    g.n(141, "LTXAVTextEncoderLoader", "ml", (5270, 1000), None, (440, 110),
        text_encoder="gemma_3_12B_it_fp8_scaled.safetensors",
        ckpt_name="LTX-2.3/ltx-2.3-22b-distilled_embeddings_connectors.safetensors", device="default")
    g.n(142, "VAELoader", "ml", (5270, 1150), None, (440, 60), vae_name="ltx-2.3-22b-distilled_video_vae.safetensors")
    g.n(143, "LTXVAudioVAELoader", "ml", (5270, 1250), None, (440, 60),
        ckpt_name="LTX-2.3/ltx-2.3-22b-distilled_audio_vae.safetensors")
    g.n(144, "LatentUpscaleModelLoader", "ml", (5270, 1350), None, (440, 60),
        model_name="ltx-2.3-spatial-upscaler-x2-1.1.safetensors")
    g.n(106, "CLIPTextEncode", "ml", (5740, 900), "negativo LTX", (320, 130), clip=L(141), text=NEG_LTX)
    g.n(113, "SolidMask", "ml", (5740, 1080), "maschera 0 = voce fissa", (240, 110), value=0.0, width=1024, height=1024)
    g.n(118, "KSamplerSelect", "ml", (6090, 900), None, (240, 60), sampler_name="euler")
    g.n(119, "ManualSigmas", "ml", (6090, 1000), "sigma stadio 1", (420, 60),
        sigmas="1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0")
    g.n(129, "ManualSigmas", "ml", (6090, 1100), "sigma stadio 2", (420, 60), sigmas="0.85, 0.7250, 0.4219, 0.0")

    # ---- 4. ciclo C: scene parlate (stesso schema a due stadi della regia, voce data e tenuta fissa)
    g.n(100, "StartLoop", "c", (5270, 50), "Ciclo scene: parlate", (260, 160), mode="List", **{"mode.list": L(71)},
        cache_iterations=False)
    g.n(101, "CortoScena", "c", (5270, 260), None, (260, 190), scena=L(100, 3))
    g.n(102, "CortoChiave", "c", (5270, 500), None, (260, 50), scena=L(100, 3))
    g.n(103, "CortoParlato", "c", (5270, 600), None, (260, 110), scena=L(100, 3))
    g.n(104, "StringConcatenate", "c", (5560, 50), "prompt scena parlata", (300, 140), string_a=L(16),
        string_b=L(103, 3), delimiter=" ")
    g.n(105, "CLIPTextEncode", "c", (5560, 240), None, (300, 100), clip=L(141), text=L(104))
    g.n(107, "LTXVConditioning", "c", (5560, 400), None, (260, 80), positive=L(105), negative=L(106), frame_rate=24.0)
    g.n(108, "LTXVPreprocess", "c", (5560, 530), None, (260, 60), image=L(102), img_compression=18)
    g.n(109, "EmptyLTXVLatentVideo", "c", (5560, 640), "meta' risoluzione (poi x2 = 1024x576)", (300, 130),
        width=512, height=288, length=L(103, 1), batch_size=1)
    g.n(110, "LTXVImgToVideoInplace", "c", (5890, 50), None, (260, 120), vae=L(142), image=L(108), latent=L(109),
        strength=0.7, bypass=False)
    g.n(112, "LTXVAudioVAEEncode", "c", (5890, 220), None, (260, 50), audio=L(103, 0), audio_vae=L(143))
    g.n(114, "SetLatentNoiseMask", "c", (5890, 310), None, (260, 50), samples=L(112), mask=L(113))
    g.n(115, "LTXVConcatAVLatent", "c", (5890, 400), None, (260, 50), video_latent=L(110), audio_latent=L(114))
    g.n(116, "RandomNoise", "c", (5890, 490), None, (260, 80), noise_seed=L(101, 2))
    g.n(117, "CFGGuider", "c", (5890, 620), None, (260, 100), model=L(140), positive=L(107, 0), negative=L(107, 1), cfg=1.0)
    g.n(120, "SamplerCustomAdvanced", "c", (6180, 50), "stadio 1", (280, 120), noise=L(116), guider=L(117),
        sampler=L(118), sigmas=L(119), latent_image=L(115))
    g.n(121, "LTXVSeparateAVLatent", "c", (6180, 220), None, (260, 50), av_latent=L(120))
    g.n(122, "LTXVCropGuides", "c", (6180, 310), None, (260, 80), positive=L(107, 0), negative=L(107, 1), latent=L(121))
    g.n(123, "LTXVLatentUpsampler", "c", (6180, 440), None, (260, 80), samples=L(122, 2), upscale_model=L(144), vae=L(142))
    g.n(124, "LTXVImgToVideoInplace", "c", (6180, 570), None, (260, 120), vae=L(142), image=L(108), latent=L(123),
        strength=1.0, bypass=False)
    g.n(126, "LTXVConcatAVLatent", "c", (6490, 50), None, (260, 50), video_latent=L(124), audio_latent=L(114))
    g.n(127, "CFGGuider", "c", (6490, 140), None, (260, 100), model=L(140), positive=L(122, 0), negative=L(122, 1), cfg=1.0)
    g.n(128, "RandomNoise", "c", (6490, 290), None, (260, 80), noise_seed=42)
    g.n(130, "SamplerCustomAdvanced", "c", (6490, 420), "stadio 2", (280, 120), noise=L(128), guider=L(127),
        sampler=L(118), sigmas=L(129), latent_image=L(126))
    g.n(131, "LTXVSeparateAVLatent", "c", (6490, 590), None, (260, 50), av_latent=L(130))
    g.n(132, "VAEDecodeTiled", "c", (6800, 50), None, (260, 150), samples=L(131), vae=L(142), tile_size=768,
        overlap=64, temporal_size=4096, temporal_overlap=4)
    g.n(133, "CreateVideo", "c", (6800, 250), "video + voce originale", (240, 80), images=L(132), audio=L(103, 0),
        fps=24.0)
    g.n(134, "CortoClip", "c", (7070, 50), "clip della scena (solo scene parlate)", (400, 450), scena=L(100, 3),
        quali="parlate", video=L(133))
    g.n(135, "EndLoop", "c", (7070, 560), "fine ciclo C", (300, 100), output_value=L(100, 3),
        **{"terminations.termination0": L(134)}, accumulate=True)

    # ---- 6. montaggio
    g.n(90, "CortoMontaggio", "f", (7550, 50), "FILM: unisce l'ultimo clip di ogni scena", (330, 200),
        progetto=L(14), numero_scene=L(11, 1), attendi=L(135), musica=L(88), volume_musica=0.8)
    g.n(91, "PreviewAny", "f", (7550, 300), "Rapporto del montaggio", (330, 250), source=L(90, 1))
    return g


# ------------------------------------------------------------------ formato API
def in_api(g):
    api = {}
    for nid, d in g.nodi.items():
        if d["tipo"] == "MarkdownNote":
            continue
        ingressi = {}
        for k, v in d["ingressi"].items():
            if k == "upload":
                continue
            ingressi[k] = [v[1], v[2]] if isinstance(v, tuple) else v
        api[nid] = {"class_type": d["tipo"], "inputs": ingressi, "_meta": {"title": d["titolo"] or d["tipo"]}}
    return api


# ------------------------------------------------------------------ formato interfaccia
WIDGET = ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO")


def _e_widget(spec):
    t = spec[0]
    if isinstance(t, list):
        return True
    if t in WIDGET:
        return not (len(spec) > 1 and isinstance(spec[1], dict) and spec[1].get("forceInput"))
    return False


def _ingressi_schema(info, nodo):
    """[(nome, spec)] nell'ordine dell'interfaccia, espandendo combo dinamiche e autogrow usati."""
    out = []
    for sezione in ("required", "optional"):
        for nome, spec in info["input"].get(sezione, {}).items():
            t = spec[0]
            if t == "COMFY_DYNAMICCOMBO_V3":
                out.append((nome, ["COMBO"]))
                scelta = nodo["ingressi"].get(nome)
                for opt in spec[1]["options"]:
                    if opt["key"] == scelta:
                        for sez2 in ("required", "optional"):
                            for n2, s2 in opt["inputs"].get(sez2, {}).items():
                                out.append((f"{nome}.{n2}", s2))
            elif t == "COMFY_AUTOGROW_V3":
                for k in nodo["ingressi"]:
                    if k.startswith(nome + "."):
                        out.append((k, ["*"]))
            else:
                out.append((nome, spec))
    return out


def _tipo(spec):
    t = spec[0]
    if isinstance(t, list) or t == "COMBO":
        return "COMBO"
    if t.startswith("COMFY_MATCHTYPE"):
        return "*"
    return t


def in_interfaccia(g, oi):
    link_id = 0
    links = []
    uscite = {}  # (nid, slot) -> [link ids]
    nodi_ui = []
    ordine = 0
    oi = dict(oi, MarkdownNote={"input": {}, "output": [], "output_name": []})  # nodo solo dell'interfaccia
    tipi_uscita = {nid: oi[d["tipo"]]["output"] for nid, d in g.nodi.items()}
    nomi_uscita = {nid: oi[d["tipo"]].get("output_name", oi[d["tipo"]]["output"]) for nid, d in g.nodi.items()}
    for nid, d in g.nodi.items():
        info = oi[d["tipo"]]
        inputs, widgets = [], []
        for nome, spec in _ingressi_schema(info, d):
            val = d["ingressi"].get(nome)
            widget = _e_widget(spec)
            ingresso = {"name": nome, "type": _tipo(spec), "link": None}
            if widget:
                ingresso["widget"] = {"name": nome}
            if isinstance(val, tuple):
                link_id += 1
                src, slot = val[1], val[2]
                tipo = tipi_uscita[src][slot]
                if tipo.startswith("COMFY_"):
                    tipo = "*"
                links.append([link_id, int(src), slot, int(nid), len(inputs), tipo])
                uscite.setdefault((src, slot), []).append(link_id)
                ingresso["link"] = link_id
                if ingresso["type"] == "*":
                    ingresso["type"] = tipo
            if widget:
                if val is None or isinstance(val, tuple):
                    opz = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                    if isinstance(spec[0], list):
                        val = spec[0][0]
                    elif "options" in opz:
                        val = opz.get("default", opz["options"][0])
                    else:
                        val = opz.get("default", 0 if spec[0] in ("INT", "FLOAT") else "")
                widgets.append(val)
                opz = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if opz.get("control_after_generate") or nome in ("seed", "noise_seed"):
                    widgets.append("fixed")
            if widget or isinstance(d["ingressi"].get(nome), tuple) or not widget:
                inputs.append(ingresso)
        if d["tipo"] == "LoadImage":
            widgets = [d["ingressi"]["image"], "image"]
        if d["tipo"] == "MarkdownNote":
            widgets = [d["ingressi"]["text"]]
            inputs = []
        nodo = {"id": int(nid), "type": d["tipo"], "pos": list(d["pos"]), "size": list(d["dim"] or (300, 100)),
                "flags": {}, "order": ordine, "mode": 0, "inputs": inputs, "outputs": [],
                "properties": {"Node name for S&R": d["tipo"]}, "widgets_values": widgets}
        if d["titolo"]:
            nodo["title"] = d["titolo"]
        nodi_ui.append(nodo)
        ordine += 1
    for nodo in nodi_ui:
        nid = str(nodo["id"])
        for slot, (tipo, nome) in enumerate(zip(tipi_uscita[nid], nomi_uscita[nid])):
            if tipo.startswith("COMFY_"):
                tipo = "*"
            nodo["outputs"].append({"name": nome, "type": tipo, "links": uscite.get((nid, slot), [])})
    # le uscite dei nodi "*" prendono il tipo dei collegamenti in ingresso (solo estetica)
    gruppi = [{"id": i + 1, "title": t, "bounding": [x, y, w, h], "color": c, "font_size": 24, "flags": {}}
              for i, (t, c, x, y, w, h) in enumerate(GRUPPI.values())]
    return {"id": "corto-cartone-v1.2", "revision": 0, "last_node_id": max(int(k) for k in g.nodi),
            "last_link_id": link_id, "nodes": nodi_ui, "links": links, "groups": gruppi, "config": {},
            "extra": {"ds": {"scale": 0.45, "offset": [1250, 100]}}, "version": 0.4}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8188")
    ap.add_argument("--uscita", default=QUI)
    ap.add_argument("--variante", choices=sorted(VARIANTI), default="base")
    a = ap.parse_args()
    if a.variante == "kiri":
        VARIANTI["kiri"]["storia"] = open(STORIA_KIRI).read()
    oi = leggi_object_info(a.url)
    g = costruisci(a.variante)
    base = VARIANTI[a.variante]["nome_file"]
    for nome, dati in ((f"{base}_api.json", in_api(g)), (f"{base}.json", in_interfaccia(g, oi))):
        p = os.path.join(a.uscita, nome)
        with open(p, "w") as fh:
            json.dump(dati, fh, indent=1, ensure_ascii=False)
        print("scritto", p)


if __name__ == "__main__":
    main()
