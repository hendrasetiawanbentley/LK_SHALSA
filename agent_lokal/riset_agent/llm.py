"""Klien minimal untuk server LLM yang kompatibel dengan API OpenAI (Ollama, llama.cpp, LM Studio, vLLM)."""
from __future__ import annotations

import re

import requests


class LLM:
    def __init__(self, base_url: str, model: str, api_key: str = "ollama", temperature: float = 0.3,
                 max_tokens: int = 4096, timeout: int = 600, embed_model: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.embed_model = embed_model or None
        self.headers = {"Authorization": f"Bearer {api_key}"}

    @classmethod
    def dari_config(cls, cfg: dict) -> "LLM":
        c = cfg["llm"]
        return cls(c["base_url"], c["model"], c.get("api_key", "ollama"), c.get("temperature", 0.3),
                   c.get("max_tokens", 4096), c.get("timeout", 600), cfg.get("embedding", {}).get("model"))

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """Kirim percakapan; kembalikan pesan assistant (dict dengan content dan mungkin tool_calls)."""
        body = {"model": self.model, "messages": messages, "temperature": self.temperature,
                "max_tokens": self.max_tokens}
        if tools:
            body["tools"] = tools
        r = requests.post(f"{self.base_url}/chat/completions", json=body, headers=self.headers,
                          timeout=self.timeout)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        msg["content"] = buang_think(msg.get("content") or "")
        return msg

    def embed(self, teks: list[str]) -> list[list[float]] | None:
        """Embedding untuk pencarian memori; None jika model embedding tidak diatur atau gagal."""
        if not self.embed_model or not teks:
            return None
        try:
            r = requests.post(f"{self.base_url}/embeddings", json={"model": self.embed_model, "input": teks},
                              headers=self.headers, timeout=120)
            r.raise_for_status()
            return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
        except (requests.RequestException, KeyError, ValueError):
            return None


def buang_think(teks: str) -> str:
    """Model penalaran (Qwen3, DeepSeek-R1) menulis <think>...</think>; tidak perlu disimpan."""
    return re.sub(r"<think>.*?</think>", "", teks, flags=re.DOTALL).strip()
