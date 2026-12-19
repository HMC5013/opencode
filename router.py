#!/usr/bin/env python3
"""Auto model router for Qwen Code Desktop Custom.
OpenAI-compatible proxy on 127.0.0.1:11435 -> Ollama 127.0.0.1:11434.
Image -> qwen3-vl:4b describes, then qwen3:8b continues.
Code -> qwen2.5-coder:7b, reasoning -> deepseek-r1:8b, else qwen3:8b.
Falls back to qwen3:8b when a specialist model is not installed.
Sticky routing: one session keeps one model to preserve Ollama KV-cache reuse;
it may switch once from the general model to a specialist, never back."""
import hashlib, json, os, subprocess, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OLLAMA = "http://127.0.0.1:11434"
LLAMA_CPP = os.environ.get("LLAMA_CPP_URL", "http://127.0.0.1:8080")
LLAMA_MODELS = {"qwen3:8b", "qwen3-vl:4b", "qwen2.5-coder:7b", "deepseek-r1:8b"}  # all models via llama.cpp when available
LLAMA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llamacpp")
_llama_proc = {"proc": None, "model": None}
_llama_lock = threading.Lock()
_llama_cache = {"ok": False, "at": 0}
MODELS = {"auto": None, "qwen3:8b": "qwen3:8b", "qwen3-vl:4b": "qwen3-vl:4b",
          "qwen2.5-coder:7b": "qwen2.5-coder:7b", "deepseek-r1:8b": "deepseek-r1:8b"}
CODE_KW = ["代码", "编程", "函数", "bug", "报错", "python", "javascript", "typescript",
           "rust", "html", "css", "脚本", "程序", "debug", "refactor", "重构", "接口", "api"]
REASON_KW = ["推理", "数学", "证明", "逻辑", "分析为什么", "计算", "方程", "概率", "think"]
EXPLICIT = [("qwen2.5-coder:7b", ["用代码模型", "切换到代码模型", "用coder", "切换到coder"]),
            ("deepseek-r1:8b", ["用推理模型", "切换到推理模型", "用deepseek", "切换到deepseek", "用r1", "切换到r1"]),
            ("qwen3:8b", ["用通用模型", "切换到通用模型", "用qwen3", "切换到qwen3"]),
            ("qwen3-vl:4b", ["用视觉模型", "切换到视觉模型", "用vl", "切换到vl"])]
SESSION_MODELS = {}
NO_THINK_MODELS = {"qwen2.5-coder:7b", "qwen3-vl:4b"}
THINK_FIELDS = ("reasoning_effort", "think", "thinking", "enable_thinking")
SESSION_LOCK = threading.Lock()
LAST_MODEL = {"model": None, "switches": 0}

def hardware_stats():
    """CPU/内存/RTX 显存与驻留模型，供桌面端状态栏插件读取（GET /stats）。"""
    out = {"model": LAST_MODEL["model"], "switches": LAST_MODEL["switches"], "backend": LAST_MODEL.get("backend", "ollama")}
    try:
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=3) as r:
            models = json.loads(r.read()).get("models", [])
        if models:
            out["resident"] = models[0].get("name")
            out["vram_gb"] = round(models[0].get("size_vram", 0) / 1e9, 1)
    except Exception:
        pass
    try:
        flags = 0x08000000 if os.name == "nt" else 0
        text = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], text=True, timeout=5,
            creationflags=flags).strip().splitlines()[0]
        util, used, total, temp = [float(x) for x in text.split(",")]
        out.update(gpu_util=int(util), vram_used_gb=round(used / 1024, 1),
                   vram_total_gb=round(total / 1024, 1), gpu_temp=int(temp))
    except Exception:
        out["gpu"] = "unavailable"
    if os.name == "nt":
        try:
            import ctypes
            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = MS(); ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            out["mem_used_pct"] = int(ms.dwMemoryLoad)
            class FT(ctypes.Structure):
                _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]
            idle, kern, user = FT(), FT(), FT()
            ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
            val = lambda f: (f.hi << 32) | f.lo
            now = (val(idle), val(kern) + val(user))
            prev = LAST_MODEL.get("cpu_prev")
            LAST_MODEL["cpu_prev"] = now
            if prev and now[1] > prev[1]:
                out["cpu_pct"] = max(0, min(100, int(100 * (1 - (now[0]-prev[0])/(now[1]-prev[1])))))
            out["mem_avail_gb"] = round(ms.ullAvailPhys / 1e9, 1)
        except Exception:
            pass
    return out

def llama_cpp_ok():
    now = time.time()
    if now - _llama_cache["at"] < 10:
        return _llama_cache["ok"]
    try:
        with urllib.request.urlopen(LLAMA_CPP + "/health", timeout=2) as r:
            ok = r.status == 200
    except Exception:
        ok = False
    _llama_cache.update(ok=ok, at=now)
    return ok

def ensure_llama_model(model):
    """Start llama-server for model, stopping previous one (single GPU residency)."""
    cfg_path = os.path.join(LLAMA_DIR, "models.json")
    exe = os.path.join(LLAMA_DIR, "llama-server.exe")
    if not (os.path.exists(cfg_path) and os.path.exists(exe)):
        return llama_cpp_ok()
    try:
        cfg = json.load(open(cfg_path, encoding="utf-8"))
    except Exception:
        return False
    entry = cfg.get(model)
    if not entry:
        return False
    with _llama_lock:
        if llama_cpp_ok() and _llama_proc["model"] in (model, None):
            _llama_proc["model"] = model
            return True
        proc = _llama_proc["proc"]
        if proc and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except Exception: proc.kill()
        args = [exe, "-m", os.path.join(LLAMA_DIR, entry["file"]),
                "--alias", model, "--host", "127.0.0.1", "--port", "8080",
                "-ngl", str(entry.get("ngl", 99)), "-c", str(entry.get("ctx", 12288)), "-fa", "on",
                "--cache-type-k", "q4_0", "--cache-type-v", "q4_0", "--parallel", "1"]
        if entry.get("mmproj"):
            args += ["--mmproj", os.path.join(LLAMA_DIR, entry["mmproj"])]
        flags = 0x08000000 if os.name == "nt" else 0
        _llama_proc["proc"] = subprocess.Popen(args, creationflags=flags,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _llama_proc["model"] = model
        _llama_cache["at"] = 0
        for _ in range(60):
            if llama_cpp_ok():
                return True
            _llama_cache["at"] = 0
            time.sleep(1)
        return False

def backend_for(model):
    if model in LLAMA_MODELS and ensure_llama_model(model):
        return LLAMA_CPP, "llama.cpp"
    return OLLAMA, "ollama"

def installed():
    have = set()
    cfg_path = os.path.join(LLAMA_DIR, "models.json")
    if os.path.exists(cfg_path):
        try:
            have |= set(json.load(open(cfg_path, encoding="utf-8")).keys())
        except Exception:
            pass
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=3) as r:
            have |= {m["name"] for m in json.loads(r.read()).get("models", [])}
    except Exception:
        pass
    return have

def pick(text, have):
    t = text.lower()
    if any(k in t for k in CODE_KW) and "qwen2.5-coder:7b" in have:
        return "qwen2.5-coder:7b"
    if any(k in t for k in REASON_KW) and "deepseek-r1:8b" in have:
        return "deepseek-r1:8b"
    return "qwen3:8b"

def message_text(m):
    c = m.get("content", "")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
    return ""

def session_key(messages):
    """Stable per-conversation key: system prompt + first user message."""
    parts = []
    for m in messages:
        if m.get("role") == "system":
            parts.append(message_text(m)[:2000])
    for m in messages:
        if m.get("role") == "user":
            parts.append(message_text(m)[:1000])
            break
    return hashlib.sha256("\n".join(parts).encode("utf-8", "ignore")).hexdigest()

def explicit_model(text, have):
    t = text.lower().replace(" ", "")
    for model, phrases in EXPLICIT:
        if model in have and any(p.replace(" ", "") in t for p in phrases):
            return model
    return None

def sticky_pick(messages, have):
    """Pick a model and keep it for the whole session (KV-cache friendly)."""
    key = session_key(messages)
    text = last_user_text(messages)
    wanted = explicit_model(text, have)
    with SESSION_LOCK:
        current = SESSION_MODELS.get(key, (None, 0))[0]
        if wanted:
            model = wanted
        elif current and current in have:
            # One-way upgrade: general -> specialist once, then stick.
            candidate = pick(text, have)
            model = candidate if current == "qwen3:8b" and candidate != current else current
        else:
            model = pick(text, have)
        SESSION_MODELS[key] = (model, time.time())
        if len(SESSION_MODELS) > 128:  # drop oldest sessions
            for old in sorted(SESSION_MODELS, key=lambda k: SESSION_MODELS[k][1])[:32]:
                SESSION_MODELS.pop(old, None)
    return model

def last_user_text(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            text = message_text(m)
            low = text.lower()
            if "system-reminder" in low or low.strip().startswith("<system"):
                continue
            return text
    return ""

def sanitize_thinking(payload, model):
    """Drop thinking controls for models that reject them (coder / VL)."""
    if model not in NO_THINK_MODELS:
        # Low/minimal effort means: answer directly, no long thinking phase.
        effort = str(payload.get("reasoning_effort", "")).lower()
        if effort in ("low", "minimal", "none"):
            payload.pop("reasoning_effort", None)
            payload["think"] = False
            # Ollama OpenAI endpoint ignores think; qwen3 soft switch works.
            for m in reversed(payload.get("messages", [])):
                if m.get("role") == "user" and isinstance(m.get("content"), str):
                    if "/no_think" not in m["content"]:
                        m["content"] += " /no_think"
                    break
            if isinstance(payload.get("extra_body"), dict):
                payload["extra_body"]["think"] = False
        return payload
    for field in THINK_FIELDS:
        payload.pop(field, None)
    for nest in ("extra_body", "options", "generationConfig"):
        if isinstance(payload.get(nest), dict):
            for field in THINK_FIELDS:
                payload[nest].pop(field, None)
    return payload

def has_image(messages):
    for m in messages:
        c = m.get("content")
        if isinstance(c, list) and any(p.get("type") in ("image_url", "image") for p in c if isinstance(p, dict)):
            return True
    return False

def describe_images(messages):
    """Ask VL model to describe images; return messages with images replaced by text."""
    req = {"model": "qwen3-vl:4b", "messages": messages, "stream": False}
    r = urllib.request.Request(OLLAMA + "/v1/chat/completions",
        data=json.dumps(req).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=300) as resp:
        desc = json.loads(resp.read())["choices"][0]["message"]["content"]
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            text = " ".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
            out.append({"role": m.get("role", "user"),
                        "content": (text + "\n[图片内容：" + desc + "]").strip()})
        else:
            out.append(m)
    return out

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        if self.path.rstrip("/").endswith("/stats"):
            body = json.dumps(hardware_stats()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
        elif self.path.rstrip("/").endswith("/models"):
            body = json.dumps({"object": "list", "data": [
                {"id": m, "object": "model"} for m in MODELS]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        messages = payload.get("messages", [])
        requested = payload.get("model", "auto")
        have = installed()
        if requested in MODELS and requested != "auto":
            model = requested
        else:
            if has_image(messages) and "qwen3-vl:4b" in have:
                try:
                    messages = describe_images(messages)
                    payload["messages"] = messages
                except Exception:
                    model = "qwen3-vl:4b"
                    payload["model"] = model
                    return self.forward(sanitize_thinking(payload, model), model)
            model = sticky_pick(messages, have)
        payload["model"] = model
        if LAST_MODEL["model"] and LAST_MODEL["model"] != model:
            LAST_MODEL["switches"] += 1
        LAST_MODEL["model"] = model
        self.forward(sanitize_thinking(payload, model), model)
    def forward(self, payload, model=None):
        base, backend = backend_for(model or payload.get("model"))
        LAST_MODEL["backend"] = backend
        r = urllib.request.Request(base + "/v1/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        try:
            resp = urllib.request.urlopen(r, timeout=3600)
        except urllib.error.HTTPError as e:
            body = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        except Exception as e:
            body = json.dumps({"error": {"message": "backend unavailable: " + str(e)}}).encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        self.send_response(200)
        self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
        self.end_headers()
        while True:
            chunk = resp.read1(1024) if hasattr(resp, "read1") else resp.read(1024)
            if not chunk:
                break
            self.wfile.write(chunk); self.wfile.flush()

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 11435), Handler).serve_forever()
