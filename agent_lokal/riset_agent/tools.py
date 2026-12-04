"""Tools untuk riset dan analisis. Setiap tool mengembalikan teks untuk dibaca model."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests

from .memori import JENIS_FAKTA, Memori

UA = {"User-Agent": "Mozilla/5.0 (riset-agent lokal)"}


def _skema(nama: str, deskripsi: str, properti: dict, wajib: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": nama, "description": deskripsi,
        "parameters": {"type": "object", "properties": properti, "required": wajib}}}


SKEMA_TOOLS = [
    _skema("cari_web", "Cari di web. Kembalikan judul, URL, dan cuplikan.",
           {"kueri": {"type": "string"}, "n": {"type": "integer", "description": "jumlah hasil, bawaan 6"}},
           ["kueri"]),
    _skema("baca_url", "Ambil teks utama dari sebuah halaman web.",
           {"url": {"type": "string"}}, ["url"]),
    _skema("daftar_file", "Daftar file di folder workspace (data, PDF, laporan).",
           {"folder": {"type": "string", "description": "subfolder relatif, bawaan '.'"}}, []),
    _skema("baca_file", "Baca file di workspace: pdf, txt, md, csv, xlsx, json. Untuk tabel, kembalikan "
           "ukuran, kolom, dan contoh baris; analisis lengkapnya pakai jalankan_python.",
           {"path": {"type": "string"}}, ["path"]),
    _skema("jalankan_python", "Jalankan kode Python di folder workspace untuk analisis data "
           "(pandas, statistik, grafik ke file). Cetak hasil dengan print().",
           {"kode": {"type": "string"}}, ["kode"]),
    _skema("simpan_sumber", "Catat sumber/rujukan yang dipakai dalam riset.",
           {"url": {"type": "string"}, "judul": {"type": "string"}, "catatan": {"type": "string"}}, ["url"]),
    _skema("ingat", "Simpan sesuatu yang penting ke memori jangka panjang.",
           {"isi": {"type": "string", "description": "satu kalimat yang berdiri sendiri"},
            "jenis": {"type": "string", "enum": list(JENIS_FAKTA)}}, ["isi"]),
    _skema("cari_memori", "Cari di memori jangka panjang (fakta, temuan, keputusan sebelumnya).",
           {"kueri": {"type": "string"}}, ["kueri"]),
    _skema("tulis_laporan", "Simpan laporan riset (Markdown) ke workspace/laporan dan ke memori.",
           {"judul": {"type": "string"}, "isi": {"type": "string"}}, ["judul", "isi"]),
]


def _slug(teks: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", teks.lower()).strip("-")[:60] or "laporan"


class KotakTools:
    def __init__(self, cfg: dict, memori: Memori, sesi_id: int,
                 konfirmasi: Callable[[str], bool] | None = None):
        self.cfg = cfg
        self.memori = memori
        self.sesi_id = sesi_id
        self.konfirmasi = konfirmasi
        self.workspace = Path(cfg["agent"]["workspace"]).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.maks = cfg["agent"].get("maks_karakter_tool", 12000)

    @property
    def skema(self) -> list[dict]:
        if self.cfg["tools"].get("run_python", True):
            return SKEMA_TOOLS
        return [s for s in SKEMA_TOOLS if s["function"]["name"] != "jalankan_python"]

    def jalankan(self, nama: str, argumen: str | dict) -> str:
        try:
            args = json.loads(argumen) if isinstance(argumen, str) else (argumen or {})
        except json.JSONDecodeError:
            return f"ERROR: argumen bukan JSON yang valid: {argumen[:200]}"
        fn = getattr(self, f"t_{nama}", None)
        if fn is None or not any(s["function"]["name"] == nama for s in self.skema):
            return f"ERROR: tool '{nama}' tidak ada"
        try:
            hasil = fn(**args)
        except TypeError as e:
            return f"ERROR: argumen salah untuk {nama}: {e}"
        except Exception as e:  # noqa: BLE001 - kesalahan tool dikembalikan ke model, bukan menghentikan agent
            return f"ERROR: {type(e).__name__}: {e}"
        if len(hasil) > self.maks:
            hasil = hasil[: self.maks] + f"\n...[dipotong, total {len(hasil)} karakter]"
        return hasil

    def _di_workspace(self, path: str) -> Path:
        p = (self.workspace / path).resolve()
        if p != self.workspace and self.workspace not in p.parents:
            raise PermissionError("path harus di dalam workspace")
        return p

    # ---------- web ----------
    def t_cari_web(self, kueri: str, n: int = 6) -> str:
        if self.cfg["tools"].get("pencarian") == "searxng":
            r = requests.get(f"{self.cfg['tools']['searxng_url'].rstrip('/')}/search",
                             params={"q": kueri, "format": "json"}, headers=UA, timeout=30)
            r.raise_for_status()
            hasil = [{"judul": h.get("title"), "url": h.get("url"), "cuplikan": h.get("content")}
                     for h in r.json().get("results", [])[:n]]
        else:
            from ddgs import DDGS
            hasil = [{"judul": h.get("title"), "url": h.get("href"), "cuplikan": h.get("body")}
                     for h in DDGS().text(kueri, max_results=n)]
        if not hasil:
            return "Tidak ada hasil."
        return "\n\n".join(f"[{i}] {h['judul']}\n{h['url']}\n{h['cuplikan']}" for i, h in enumerate(hasil, 1))

    def t_baca_url(self, url: str) -> str:
        from bs4 import BeautifulSoup
        r = requests.get(url, headers=UA, timeout=30)
        r.raise_for_status()
        if "pdf" in r.headers.get("content-type", ""):
            from io import BytesIO
            return _teks_pdf(BytesIO(r.content))
        soup = BeautifulSoup(r.text, "html.parser")
        for t in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
            t.decompose()
        utama = soup.find("article") or soup.find("main") or soup.body or soup
        teks = re.sub(r"\n{3,}", "\n\n", utama.get_text("\n", strip=True))
        judul = soup.title.get_text(strip=True) if soup.title else ""
        return f"# {judul}\n{url}\n\n{teks}"

    # ---------- file dan analisis ----------
    def t_daftar_file(self, folder: str = ".") -> str:
        d = self._di_workspace(folder)
        if not d.is_dir():
            return f"ERROR: {folder} bukan folder"
        baris = [f"{p.relative_to(self.workspace)}{'/' if p.is_dir() else ''}  ({p.stat().st_size} B)"
                 for p in sorted(d.rglob("*")) if not p.name.startswith(".") and "_skrip" not in p.parts]
        return "\n".join(baris[:300]) or "(kosong)"

    def t_baca_file(self, path: str) -> str:
        p = self._di_workspace(path)
        suf = p.suffix.lower()
        if suf == ".pdf":
            return _teks_pdf(p)
        if suf in (".csv", ".xlsx", ".xls", ".parquet"):
            import pandas as pd
            if suf == ".csv":
                df = pd.read_csv(p)
            elif suf == ".parquet":
                df = pd.read_parquet(p)
            else:
                lembar = pd.read_excel(p, sheet_name=None)
                return "\n\n".join(f"## sheet {n}\n{_ringkas_df(df)}" for n, df in lembar.items())
            return _ringkas_df(df)
        return p.read_text(encoding="utf-8", errors="replace")

    def t_jalankan_python(self, kode: str) -> str:
        if not self.cfg["tools"].get("run_python", True):
            return "ERROR: jalankan_python dimatikan di config"
        if self.cfg["tools"].get("konfirmasi_python", True) and self.konfirmasi and not self.konfirmasi(kode):
            return "DIBATALKAN: pengguna menolak menjalankan kode ini."
        folder = self.workspace / "_skrip"
        folder.mkdir(exist_ok=True)
        skrip = folder / f"s{datetime.now():%Y%m%d_%H%M%S_%f}.py"
        skrip.write_text(kode, encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(skrip)], cwd=self.workspace, capture_output=True, text=True,
                               timeout=self.cfg["tools"].get("timeout_python", 120))
        except subprocess.TimeoutExpired:
            return "ERROR: waktu habis"
        keluaran = r.stdout + (f"\n[stderr]\n{r.stderr}" if r.stderr.strip() else "")
        return f"[exit {r.returncode}]\n{keluaran.strip() or '(tidak ada output; pakai print())'}"

    # ---------- memori ----------
    def t_simpan_sumber(self, url: str, judul: str = "", catatan: str = "") -> str:
        i = self.memori.tambah_sumber(url, judul, catatan, self.sesi_id)
        return f"Sumber #{i} disimpan."

    def t_ingat(self, isi: str, jenis: str = "fakta") -> str:
        i = self.memori.tambah_fakta(isi, jenis, "agent", self.sesi_id)
        return f"Disimpan ke memori (#{i}, {jenis})."

    def t_cari_memori(self, kueri: str) -> str:
        hasil = self.memori.cari(kueri, n=10)
        if not hasil:
            return "Tidak ada yang relevan di memori."
        return "\n".join(f"- [{h['jenis']}, {h['waktu'][:10]}] {h['isi']}" for h in hasil)

    def t_tulis_laporan(self, judul: str, isi: str) -> str:
        folder = self.workspace / "laporan"
        folder.mkdir(exist_ok=True)
        p = folder / f"{datetime.now():%Y%m%d}-{_slug(judul)}.md"
        p.write_text(f"# {judul}\n\n{isi}\n", encoding="utf-8")
        self.memori.tambah_catatan(judul, isi, "agent")
        return f"Laporan disimpan: {p.relative_to(self.workspace)}"


def _teks_pdf(sumber) -> str:
    from pypdf import PdfReader
    pdf = PdfReader(sumber)
    bagian = [f"--- halaman {i} ---\n{(h.extract_text() or '').strip()}" for i, h in enumerate(pdf.pages, 1)]
    return f"PDF {len(pdf.pages)} halaman\n\n" + "\n\n".join(bagian)


def _ringkas_df(df) -> str:
    return (f"{df.shape[0]} baris x {df.shape[1]} kolom\n"
            f"kolom dan tipe:\n{df.dtypes.to_string()}\n\n"
            f"10 baris pertama:\n{df.head(10).to_string()}\n\n"
            f"statistik:\n{df.describe(include='all').T.head(40).to_string()}")
