#!/usr/bin/env python3
"""OpenCode 本地多模型定制版 · 一期配置生成器（Windows）。

生成 ~/.config/opencode/opencode.json：
- 只接本地路由 127.0.0.1:11435（粘性路由 + thinking 剥离），不接云端；
- 四个本地模型 + Auto，上下文统一 16384；
- 关闭分享与自动更新；安全默认权限；离线优先。
同时写入 Ollama GPU 优化环境变量（需重启 Ollama 生效）。
"""
import json
import os
import shutil
import time
from pathlib import Path

MODELS = ["auto", "qwen3:8b", "qwen2.5-coder:7b", "qwen3-vl:4b", "deepseek-r1:8b"]
CONTEXT = 16384

CONFIG = {
    "$schema": "https://opencode.ai/config.json",
    "model": "ollama/auto",
    "small_model": "ollama/auto",
    "share": "disabled",
    "autoupdate": False,
    "provider": {
        "ollama": {
            "npm": "@ai-sdk/openai-compatible",
            "name": "Ollama 本地（粘性路由）",
            "options": {"baseURL": "http://127.0.0.1:11435/v1", "apiKey": "ollama"},
            "models": {
                m: {
                    "name": "Auto（自动调用模型）" if m == "auto" else m,
                    "limit": {"context": CONTEXT, "output": 2048},
                }
                for m in MODELS
            },
        }
    },
    "enabled_providers": ["ollama"],
    "permission": {
        "edit": "ask",
        "bash": "ask",
        "webfetch": "deny",
        "websearch": "deny",
        "external_directory": "deny",
        "doom_loop": "ask",
    },
    "compaction": {"auto": True, "prune": True, "reserved": 2048},
    "mcp": {},
    "lsp": False,
    "formatter": False,
}

OLLAMA_ENV = {
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q4_0",
    "OLLAMA_CONTEXT_LENGTH": str(CONTEXT),
    "OLLAMA_KEEP_ALIVE": "30m",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_NUM_PARALLEL": "1",
}


def main() -> None:
    cfg_dir = Path.home() / ".config" / "opencode"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "opencode.json"
    if cfg_path.exists():
        backup = cfg_path.with_suffix(f".json.bak-{time.strftime('%Y%m%d%H%M%S')}")
        shutil.copy2(cfg_path, backup)
        print(f"已备份旧配置: {backup}")
    cfg_path.write_text(json.dumps(CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入配置: {cfg_path}")

    if os.name == "nt":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            for name, value in OLLAMA_ENV.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        print("Ollama GPU 优化环境变量已写入（上下文 16384、KV q4_0、单模型驻留）。")
        print("请从系统托盘完全退出 Ollama 后重新打开，再启动 OpenCode。")
    else:
        for name, value in OLLAMA_ENV.items():
            print(f"export {name}={value}")


if __name__ == "__main__":
    main()
