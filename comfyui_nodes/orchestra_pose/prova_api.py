#!/usr/bin/env python3
"""Prova via API: carica un PNG, esegue workflows/posa_dwpose_api.json, stampa il percorso del JSON.
Uso: python3 prova_api.py <immagine.png> [http://172.20.0.1:8188]"""
import json, os, sys, time, urllib.parse, urllib.request, uuid

img = sys.argv[1]
comfy = sys.argv[2] if len(sys.argv) > 2 else "http://172.20.0.1:8188"
wf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "workflows", "posa_dwpose_api.json")

b = uuid.uuid4().hex
body = (f"--{b}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{os.path.basename(img)}\"\r\n"
        "Content-Type: image/png\r\n\r\n").encode() + open(img, "rb").read() + f"\r\n--{b}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{b}--\r\n".encode()
req = urllib.request.Request(f"{comfy}/upload/image", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
up = json.load(urllib.request.urlopen(req))

wf = json.load(open(wf_path))
wf["1"]["inputs"]["image"] = (up.get("subfolder") + "/" if up.get("subfolder") else "") + up["name"]
stem = os.path.splitext(os.path.basename(img))[0]
wf["3"]["inputs"]["filename_prefix"] = f"posa/{stem}"
wf["4"]["inputs"]["filename_prefix"] = f"posa/{stem}_anteprima"
req = urllib.request.Request(f"{comfy}/prompt", json.dumps({"prompt": wf}).encode(), {"Content-Type": "application/json"})
pid = json.load(urllib.request.urlopen(req))["prompt_id"]
t0 = time.time()
while True:
    h = json.load(urllib.request.urlopen(f"{comfy}/history/{pid}")).get(pid)
    if h and h.get("status", {}).get("completed") is not None:
        break
    if time.time() - t0 > 300:
        sys.exit("timeout")
    time.sleep(0.5)
st = h["status"]
if st.get("status_str") != "success":
    sys.exit(json.dumps(st)[:2000])
j = h["outputs"]["3"]["pose_json"][0]
q = urllib.parse.urlencode(j)
pose = json.load(urllib.request.urlopen(f"{comfy}/view?{q}"))
print(json.dumps({"prompt_id": pid, "json": j, "view": f"{comfy}/view?{q}",
                  "persone": len(pose["people"]), "secondi": round(time.time() - t0, 1)}))
