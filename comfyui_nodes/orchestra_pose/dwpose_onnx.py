"""DWPose su ONNX Runtime, solo CPU (nessuna GPU, nessuna rete).

Rilevatore persone: YOLOX-L (yolox_l.onnx, 640x640, input BGR 0..255).
Posa: DWPose RTMPose-L wholebody 133 punti (dw-ll_ucoco_384.onnx, 288x384, input RGB normalizzato).
Pre/post-elaborazione equivalente a quella di DWPose / comfyui_controlnet_aux (Apache-2.0).
Uscita: per persona i 18 punti del corpo in ordine OpenPose, in pixel dell'immagine originale.
"""
import os
import threading

import cv2
import numpy as np
import onnxruntime as ort

DET_FILE = "yolox_l.onnx"
POSE_FILE = "dw-ll_ucoco_384.onnx"

OPENPOSE_18 = ["nose", "neck", "rsho", "relb", "rwri", "lsho", "lelb", "lwri",
               "rhip", "rknee", "rank", "lhip", "lknee", "lank", "reye", "leye", "rear", "lear"]
# indice COCO-17 per ciascun punto OpenPose-18 (None = collo, media delle spalle)
_COCO_FOR_OP = [0, None, 6, 8, 10, 5, 7, 9, 12, 14, 16, 11, 13, 15, 2, 1, 4, 3]

_lock = threading.Lock()
_sessions = {}


def _session(path):
    with _lock:
        s = _sessions.get(path)
        if s is None:
            if not os.path.isfile(path):
                raise FileNotFoundError(f"peso DWPose mancante: {path} (scaricarlo una volta, vedi README)")
            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            s = ort.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
            _sessions[path] = s
        return s


# ---------------------------------------------------------------- rilevatore YOLOX
def _nms(boxes, scores, thr):
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]]); yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]]); yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1 + 1) * np.maximum(0.0, yy2 - yy1 + 1)
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(ovr <= thr)[0] + 1]
    return keep


def detect_people(img_bgr, det_path, score_thr=0.3, nms_thr=0.45):
    """Riquadri xyxy (pixel) e punteggi delle persone."""
    inp = (640, 640)
    h, w = img_bgr.shape[:2]
    r = min(inp[0] / h, inp[1] / w)
    padded = np.full((inp[0], inp[1], 3), 114, dtype=np.uint8)
    resized = cv2.resize(img_bgr, (int(w * r), int(h * r)), interpolation=cv2.INTER_LINEAR)
    padded[: resized.shape[0], : resized.shape[1]] = resized
    x = np.ascontiguousarray(padded.transpose(2, 0, 1), dtype=np.float32)[None]
    s = _session(det_path)
    out = s.run(None, {s.get_inputs()[0].name: x})[0]

    grids, strides = [], []
    for st in (8, 16, 32):
        hs, ws = inp[0] // st, inp[1] // st
        xv, yv = np.meshgrid(np.arange(ws), np.arange(hs))
        g = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(g)
        strides.append(np.full((*g.shape[:2], 1), st))
    grids = np.concatenate(grids, 1); strides = np.concatenate(strides, 1)
    out[..., :2] = (out[..., :2] + grids) * strides
    out[..., 2:4] = np.exp(out[..., 2:4]) * strides
    p = out[0]
    boxes = np.empty_like(p[:, :4])
    boxes[:, 0] = p[:, 0] - p[:, 2] / 2; boxes[:, 1] = p[:, 1] - p[:, 3] / 2
    boxes[:, 2] = p[:, 0] + p[:, 2] / 2; boxes[:, 3] = p[:, 1] + p[:, 3] / 2
    boxes /= r
    person = p[:, 4] * p[:, 5]  # classe 0 = persona
    m = person > score_thr
    boxes, scores = boxes[m], person[m]
    if len(scores) == 0:
        return np.zeros((0, 4), np.float32), np.zeros((0,), np.float32)
    keep = _nms(boxes, scores, nms_thr)
    boxes = boxes[keep]
    boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, w - 1)
    boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, h - 1)
    return boxes.astype(np.float32), scores[keep].astype(np.float32)


# ---------------------------------------------------------------- posa RTMPose (SimCC)
def _rotate(pt, rad):
    sn, cs = np.sin(rad), np.cos(rad)
    return np.array([pt[0] * cs - pt[1] * sn, pt[0] * sn + pt[1] * cs])


def _third(a, b):
    d = a - b
    return b + np.r_[-d[1], d[0]]


def _warp(center, scale, out_wh):
    src_w = scale[0]
    dst_w, dst_h = out_wh
    src = np.zeros((3, 2), np.float32); dst = np.zeros((3, 2), np.float32)
    src[0] = center
    src[1] = center + _rotate(np.array([0.0, src_w * -0.5]), 0.0)
    src[2] = _third(src[0], src[1])
    dst[0] = [dst_w * 0.5, dst_h * 0.5]
    dst[1] = dst[0] + np.array([0.0, dst_w * -0.5])
    dst[2] = _third(dst[0], dst[1])
    return cv2.getAffineTransform(src, dst)


def estimate_pose(img_rgb, box, pose_path):
    """133 punti (x, y) in pixel e punteggi per un riquadro."""
    in_w, in_h = 288, 384
    x1, y1, x2, y2 = box
    center = np.array([(x1 + x2) / 2, (y1 + y2) / 2], np.float32)
    scale = np.array([x2 - x1, y2 - y1], np.float32) * 1.25
    ar = in_w / in_h
    if scale[0] > scale[1] * ar:
        scale = np.array([scale[0], scale[0] / ar], np.float32)
    else:
        scale = np.array([scale[1] * ar, scale[1]], np.float32)
    crop = cv2.warpAffine(img_rgb, _warp(center, scale, (in_w, in_h)), (in_w, in_h), flags=cv2.INTER_LINEAR)
    mean = np.array([123.675, 116.28, 103.53], np.float32)
    std = np.array([58.395, 57.12, 57.375], np.float32)
    x = ((crop.astype(np.float32) - mean) / std).transpose(2, 0, 1)[None]
    s = _session(pose_path)
    simcc_x, simcc_y = s.run(None, {s.get_inputs()[0].name: np.ascontiguousarray(x)})[:2]
    sx, sy = simcc_x[0], simcc_y[0]  # (K, Wx), (K, Wy)
    lx, ly = sx.argmax(1), sy.argmax(1)
    vals = np.minimum(sx.max(1), sy.max(1))
    kpts = np.stack([lx, ly], 1).astype(np.float32) / 2.0  # simcc_split_ratio
    kpts = kpts / np.array([in_w, in_h], np.float32) * scale + center - scale / 2
    return kpts, vals.astype(np.float32)


def to_openpose18(kpts, scores):
    """Lista di 18 [x, y, c] in ordine OpenPose dai primi 17 punti COCO."""
    out = []
    for ci in _COCO_FOR_OP:
        if ci is None:
            x, y = (kpts[5] + kpts[6]) / 2
            c = float(min(scores[5], scores[6]))
        else:
            x, y = kpts[ci]
            c = float(scores[ci])
        out.append([float(x), float(y), c])
    return out


def detect(img_rgb_u8, model_dir, det_thr=0.3, kp_thr=0.3):
    """Persone sull'immagine RGB uint8: lista di dict con bbox, score e 18 punti."""
    det_path = os.path.join(model_dir, DET_FILE)
    pose_path = os.path.join(model_dir, POSE_FILE)
    bgr = cv2.cvtColor(img_rgb_u8, cv2.COLOR_RGB2BGR)
    boxes, bscores = detect_people(bgr, det_path, det_thr)
    people = []
    for b, bs in zip(boxes, bscores):
        k, s = estimate_pose(img_rgb_u8, b, pose_path)
        op = to_openpose18(k, s)
        people.append({
            "bbox_xyxy": [round(float(v), 1) for v in b],
            "det_score": round(float(bs), 4),
            "keypoints": {n: {"x": round(p[0], 1), "y": round(p[1], 1), "c": round(p[2], 4),
                              "visibile": p[2] > kp_thr} for n, p in zip(OPENPOSE_18, op)},
            "pose_keypoints_2d": [v for p in op for v in (round(p[0], 1), round(p[1], 1), round(p[2], 4))],
        })
    people.sort(key=lambda q: q["bbox_xyxy"][0])  # da sinistra a destra
    return people


_LIMBS = [(1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10), (1, 11), (11, 12),
          (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17)]


def draw(img_rgb_u8, people, kp_thr=0.3):
    canvas = img_rgb_u8.copy()
    for i, p in enumerate(people):
        pts = [(p["keypoints"][n]["x"], p["keypoints"][n]["y"], p["keypoints"][n]["c"]) for n in OPENPOSE_18]
        for a, b in _LIMBS:
            if pts[a][2] > kp_thr and pts[b][2] > kp_thr:
                cv2.line(canvas, (int(pts[a][0]), int(pts[a][1])), (int(pts[b][0]), int(pts[b][1])), (0, 255, 0), 2)
        for x, y, c in pts:
            if c > kp_thr:
                cv2.circle(canvas, (int(x), int(y)), 3, (255, 0, 0), -1)
        x1, y1, x2, y2 = map(int, p["bbox_xyxy"])
        cv2.rectangle(canvas, (x1, y1), (x2, y2), (255, 255, 0), 1)
        cv2.putText(canvas, str(i), (x1 + 3, y1 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 0), 2)
    return canvas
