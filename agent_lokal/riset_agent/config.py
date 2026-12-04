from __future__ import annotations

import copy
from pathlib import Path

import yaml

BAWAAN = {
    "llm": {"base_url": "http://localhost:11434/v1", "api_key": "ollama", "model": "qwen3:14b",
            "temperature": 0.3, "max_tokens": 4096, "timeout": 600},
    "embedding": {"model": "nomic-embed-text"},
    "memori": {"path": "data/memori.db", "fakta_per_giliran": 6},
    "agent": {"maks_langkah": 12, "workspace": "workspace", "maks_karakter_tool": 12000},
    "tools": {"pencarian": "ddgs", "searxng_url": "http://localhost:8080", "run_python": True,
              "konfirmasi_python": True, "timeout_python": 120},
}


def _gabung(dasar: dict, tambahan: dict) -> dict:
    hasil = copy.deepcopy(dasar)
    for k, v in (tambahan or {}).items():
        if isinstance(v, dict) and isinstance(hasil.get(k), dict):
            hasil[k] = _gabung(hasil[k], v)
        else:
            hasil[k] = v
    return hasil


def muat(path: str | Path = "config.yaml") -> dict:
    """Baca config.yaml; path relatif di dalamnya dihitung dari folder config itu."""
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = _gabung(BAWAAN, data or {})
    akar = path.resolve().parent
    for bagian, kunci in (("memori", "path"), ("agent", "workspace")):
        p = Path(cfg[bagian][kunci])
        cfg[bagian][kunci] = str(p if p.is_absolute() else akar / p)
    return cfg
