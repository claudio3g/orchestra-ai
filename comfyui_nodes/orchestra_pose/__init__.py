"""Nodi ComfyUI di Orchestra per la posa delle persone (DWPose ONNX su CPU).

- OrchestraDWPose: IMAGE -> POSE_KEYPOINT (per immagine: persone con 18 punti OpenPose in pixel) + IMAGE (anteprima)
- OrchestraSalvaPosaJSON: POSE_KEYPOINT -> file JSON in output/, elencato in /history (chiave "pose_json")
Pesi in models/detection/dwpose/ (yolox_l.onnx, dw-ll_ucoco_384.onnx). Mai GPU, mai rete.
"""
import json
import os

import numpy as np
import torch

import folder_paths

from . import dwpose_onnx as dw

MODEL_DIR = os.path.join(folder_paths.models_dir, "detection", "dwpose")
VERSION = "1.0.0"


class OrchestraDWPose:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "soglia_persona": ("FLOAT", {"default": 0.3, "min": 0.01, "max": 1.0, "step": 0.01}),
            "soglia_punto": ("FLOAT", {"default": 0.3, "min": 0.0, "max": 1.0, "step": 0.01}),
        }}

    RETURN_TYPES = ("POSE_KEYPOINT", "IMAGE")
    RETURN_NAMES = ("pose_keypoint", "anteprima")
    FUNCTION = "run"
    CATEGORY = "orchestra/posa"

    def run(self, image, soglia_persona, soglia_punto):
        poses, previews = [], []
        for frame in image:
            rgb = (frame.cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
            h, w = rgb.shape[:2]
            people = dw.detect(rgb, MODEL_DIR, soglia_persona, soglia_punto)
            poses.append({
                "formato": "openpose18_pixel",
                "versione_nodo": VERSION,
                "dispositivo": "cpu (onnxruntime CPUExecutionProvider)",
                "modello": {"rilevatore": dw.DET_FILE, "posa": dw.POSE_FILE},
                "canvas_width": w, "canvas_height": h,
                "ordine_punti": dw.OPENPOSE_18,
                "soglia_punto": soglia_punto,
                "people": people,
            })
            previews.append(torch.from_numpy(dw.draw(rgb, people, soglia_punto).astype(np.float32) / 255.0))
        return (poses, torch.stack(previews))


class OrchestraSalvaPosaJSON:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "pose_keypoint": ("POSE_KEYPOINT",),
            "filename_prefix": ("STRING", {"default": "posa/posa"}),
        }}

    RETURN_TYPES = ()
    FUNCTION = "save"
    OUTPUT_NODE = True
    CATEGORY = "orchestra/posa"

    def save(self, pose_keypoint, filename_prefix):
        out_dir = folder_paths.get_output_directory()
        full_dir, name, counter, subfolder, _ = folder_paths.get_save_image_path(filename_prefix, out_dir)
        fname = f"{name}_{counter:05}.json"
        data = pose_keypoint if len(pose_keypoint) != 1 else pose_keypoint[0]
        with open(os.path.join(full_dir, fname), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        return {"ui": {"pose_json": [{"filename": fname, "subfolder": subfolder, "type": "output"}]}}


NODE_CLASS_MAPPINGS = {"OrchestraDWPose": OrchestraDWPose, "OrchestraSalvaPosaJSON": OrchestraSalvaPosaJSON}
NODE_DISPLAY_NAME_MAPPINGS = {"OrchestraDWPose": "Posa DWPose (CPU, Orchestra)",
                              "OrchestraSalvaPosaJSON": "Salva posa JSON (Orchestra)"}
