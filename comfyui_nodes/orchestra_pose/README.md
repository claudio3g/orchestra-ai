# orchestra_pose — posa delle persone in ComfyUI (DWPose ONNX, solo CPU)

Pacchetto di nodi ComfyUI versionato nel repository Orchestra e collegato in ComfyUI con un link simbolico:

```bash
ln -s ../../comfyui_nodes/orchestra_pose ~/ai-sessioni/ComfyUI/custom_nodes/orchestra_pose
```

## Nodi

| Nodo (`class_type`) | Ingresso | Uscita |
|---|---|---|
| `OrchestraDWPose` ("Posa DWPose (CPU, Orchestra)") | `IMAGE`, `soglia_persona` (0.3), `soglia_punto` (0.3) | `POSE_KEYPOINT` (una voce per immagine), `IMAGE` (anteprima con scheletri) |
| `OrchestraSalvaPosaJSON` ("Salva posa JSON (Orchestra)") | `POSE_KEYPOINT`, `filename_prefix` (`posa/posa`) | file `output/<prefix>_00001.json`, elencato in `/history/<id>` → `outputs.<nodo>.pose_json` e leggibile con `/view` |

## Formato del JSON

```json
{
 "formato": "openpose18_pixel", "versione_nodo": "1.0.0",
 "dispositivo": "cpu (onnxruntime CPUExecutionProvider)",
 "canvas_width": 1280, "canvas_height": 720,
 "ordine_punti": ["nose","neck","rsho","relb","rwri","lsho","lelb","lwri","rhip","rknee","rank","lhip","lknee","lank","reye","leye","rear","lear"],
 "soglia_punto": 0.3,
 "people": [
  {"bbox_xyxy": [x1,y1,x2,y2], "det_score": 0.89,
   "keypoints": {"nose": {"x": 552.3, "y": 240.1, "c": 0.958, "visibile": true}, "...": {}},
   "pose_keypoints_2d": [x, y, c, "... 18 terne nello stesso ordine"]}
 ]
}
```

- Coordinate in **pixel dell'immagine** d'ingresso; le persone sono ordinate da sinistra a destra (`bbox_xyxy[0]`).
- `c` è il punteggio SimCC di DWPose (circa 0..1, può superare 1 di poco); `visibile` = `c > soglia_punto`.
- `neck` non esiste in COCO: è la media delle spalle, con `c = min(c_rsho, c_lsho)`.
- Con un batch di più immagini il JSON è una lista di questi oggetti; con una sola immagine è l'oggetto.

## Modelli (scaricati una sola volta, mai a runtime)

In `ComfyUI/models/detection/dwpose/` (fuori da git), da <https://huggingface.co/yzd-v/DWPose>, licenza Apache-2.0:

| File | Ruolo | Byte | sha256 |
|---|---|---|---|
| `yolox_l.onnx` | rilevatore di persone YOLOX-L, 640x640 | 216746733 | `7860ae79de6c89a3c1eb72ae9a2756c0ccfbe04b7791bb5880afabd97855a411` |
| `dw-ll_ucoco_384.onnx` | posa wholebody 133 punti (si usano i 17 del corpo), 288x384 | 134399116 | `724f4ff2439ed61afb86fb8a1951ec39c6220682803b4a8bd4f598cd913b1843` |

## Scelte

- **Solo CPU**: `onnxruntime` del venv di ComfyUI (già installato, nessun `pip`) con `CPUExecutionProvider`. Il nodo non tocca nessuna GPU,
  quindi non usa mai la 3090 (che resta a Ollama) qualunque sia la GPU assegnata a ComfyUI. Tempo misurato: circa 1-2 s per un fotogramma 1280x720 con 8 persone.
- **Niente `comfyui_controlnet_aux`**: richiederebbe molte dipendenze `pip` e scarica i pesi da internet al primo uso; qui servono solo i punti in JSON.
- La pre/post-elaborazione (YOLOX + RTMPose SimCC, padding 1.25, normalizzazione mmpose) è quella di DWPose/controlnet_aux (Apache-2.0).

## Prova

```bash
python3 comfyui_nodes/orchestra_pose/prova_api.py ComfyUI/output/previz/regia_hermes/fot_120_00003__previz.png
```

Carica il PNG con `/upload/image`, invia `workflows/posa_dwpose_api.json` a `/prompt`, attende `/history/<id>` e legge il JSON con `/view`.
Esito del 4/12/2026: `ComfyUI/output/posa/fot_120_00003__previz_00001.json`, 8 persone, 2,1 s, su CPU.
