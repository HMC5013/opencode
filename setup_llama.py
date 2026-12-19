#!/usr/bin/env python3
"""Link all four Ollama GGUF models into llamacpp/ and write models.json.
Run BEFORE uninstalling Ollama. After this, Ollama is no longer needed."""
import json, os, shutil, sys
home = os.path.expanduser("~")
base = os.path.join(home, ".ollama", "models")
dest_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llamacpp")
os.makedirs(dest_dir, exist_ok=True)
WANT = {
    "qwen3:8b": ("qwen3", "8b", 8192, 34),
    "qwen3-vl:4b": ("qwen3-vl", "4b", 8192, 99),
    "qwen2.5-coder:7b": ("qwen2.5-coder", "7b", 12288, 34),
    "deepseek-r1:8b": ("deepseek-r1", "8b", 8192, 34),
}
cfg = {}
for name, (repo, tag, ctx, ngl) in WANT.items():
    manifest = os.path.join(base, "manifests", "registry.ollama.ai", "library", repo, tag)
    if not os.path.exists(manifest):
        print("SKIP (not in Ollama):", name); continue
    data = json.load(open(manifest, encoding="utf-8"))
    entry = {"ctx": ctx, "ngl": ngl}
    for layer in data.get("layers", []):
        mt = layer.get("mediaType", "")
        digest = layer["digest"].replace(":", "-")
        blob = os.path.join(base, "blobs", digest)
        if "model" in mt:
            dest = os.path.join(dest_dir, name.replace(":", "-") + ".gguf")
            if os.path.exists(dest): os.remove(dest)
            try: os.link(blob, dest)
            except OSError: shutil.copy2(blob, dest)
            entry["file"] = os.path.basename(dest)
        elif "projector" in mt:
            dest = os.path.join(dest_dir, name.replace(":", "-") + "-mmproj.gguf")
            if os.path.exists(dest): os.remove(dest)
            try: os.link(blob, dest)
            except OSError: shutil.copy2(blob, dest)
            entry["mmproj"] = os.path.basename(dest)
    if "file" in entry:
        cfg[name] = entry
        print("OK", name, entry)
json.dump(cfg, open(os.path.join(dest_dir, "models.json"), "w", encoding="utf-8"), indent=2)
print("Wrote models.json with", len(cfg), "models ->", dest_dir)
print("Put llama-server.exe + cudart DLLs into", dest_dir, "then restart router.")
