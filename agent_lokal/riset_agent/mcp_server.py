"""MCP server agar Claude (Claude Code / Claude Desktop) bisa membaca dan menulis memori agent langsung.

Daftarkan di Claude Code:
    claude mcp add memori-riset -- riset-mcp --config /path/ke/agent_lokal/config.yaml
"""
from __future__ import annotations

import argparse

from . import config
from .export import buat_dump
from .llm import LLM
from .memori import Memori

try:  # mcp >= 2
    from mcp.server import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server


def buat_server(memori: Memori):
    srv = _Server("memori-riset", instructions=(
        "Memori jangka panjang dari agent riset lokal milik pengguna. Panggil dump_memori atau cari_memori "
        "di awal tugas riset untuk mendapat konteks; simpan temuan dan keputusan penting dengan tambah_fakta."))

    @srv.tool()
    def dump_memori(topik: str = "", maks_karakter: int = 40000) -> str:
        """Seluruh memori (profil, proyek, temuan, ringkasan sesi, sumber) dalam Markdown; opsional difokuskan ke topik."""
        return buat_dump(memori, topik or None, maks_karakter)

    @srv.tool()
    def cari_memori(kueri: str, n: int = 10) -> str:
        """Cari fakta/temuan yang relevan dengan kueri."""
        hasil = memori.cari(kueri, n=n)
        return "\n".join(f"#{h['id']} [{h['jenis']}, {h['waktu'][:10]}] {h['isi']}" for h in hasil) or "(kosong)"

    @srv.tool()
    def ringkasan_sesi(n: int = 10) -> str:
        """Ringkasan sesi riset terakhir."""
        return "\n\n".join(f"{s['mulai'][:10]} · {s['judul']}\n{s['ringkasan']}"
                           for s in memori.sesi_terakhir(n)) or "(belum ada)"

    @srv.tool()
    def tambah_fakta(isi: str, jenis: str = "temuan") -> str:
        """Simpan satu kalimat ke memori agent. jenis: fakta, profil, proyek, keputusan, temuan, pertanyaan."""
        return f"disimpan #{memori.tambah_fakta(isi, jenis, 'claude')}"

    @srv.tool()
    def tambah_catatan(judul: str, isi: str) -> str:
        """Simpan dokumen panjang (laporan, analisis) sebagai catatan di memori agent."""
        return f"catatan #{memori.tambah_catatan(judul, isi, 'claude')}"

    return srv


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    a = ap.parse_args(argv)
    cfg = config.muat(a.config)
    memori = Memori(cfg["memori"]["path"], LLM.dari_config(cfg).embed)
    buat_server(memori).run()


if __name__ == "__main__":
    main()
