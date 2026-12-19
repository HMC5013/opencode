#!/usr/bin/env python3
"""Find qwen3:8b GGUF inside Ollama storage and link it as llamacpp/model.gguf."""
import json, os, shutil, sys
home = os.path.expanduser("~")
manifest = os.path.join(home, ".ollama", "models", "manifests", "registry.ollama.ai", "library", "qwen3", "8b")
if not os.path.exists(manifest):
    sys.exit("Ollama manifest not found: " + manifest)
data = json.load(open(manifest, encoding="utf-8"))
digest = None
for layer in data.get("layers", []):
    if "model" in layer.get("mediaType", ""):
        digest = layer["digest"].replace(":", "-")
if not digest:
    sys.exit("Model layer not found in manifest")
blob = os.path.join(home, ".ollama", "models", "blobs", digest)
dest_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llamacpp")
os.makedirs(dest_dir, exist_ok=True)
dest = os.path.join(dest_dir, "model.gguf")
if os.path.exists(dest):
    os.remove(dest)
try:
    os.link(blob, dest)
    print("Hard-linked GGUF ->", dest)
except OSError:
    shutil.copy2(blob, dest)
    print("Copied GGUF ->", dest)
print("Next: put llama-server.exe + cudart DLLs into", dest_dir, "then run start-llama.bat")
