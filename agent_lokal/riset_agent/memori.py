"""Memori jangka panjang di SQLite.

Tiga lapisan:
- episodik : sesi dan pesan (log lengkap, plus rating untuk data fine-tuning)
- semantik : fakta yang disarikan, dengan embedding untuk pencarian
- ringkasan: ringkasan per sesi
Ditambah sumber (URL/rujukan riset) dan catatan (laporan, hasil impor dari Claude).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

JENIS_FAKTA = ("fakta", "profil", "proyek", "keputusan", "temuan", "pertanyaan")

SKEMA = """
CREATE TABLE IF NOT EXISTS sesi (
    id INTEGER PRIMARY KEY, mulai TEXT, judul TEXT, ringkasan TEXT,
    rating INTEGER DEFAULT 0          -- 1 bagus, -1 jelek, 0 belum dinilai
);
CREATE TABLE IF NOT EXISTS pesan (
    id INTEGER PRIMARY KEY, sesi_id INTEGER, waktu TEXT,
    peran TEXT,                       -- user, assistant, tool, koreksi
    isi TEXT, nama_tool TEXT
);
CREATE TABLE IF NOT EXISTS fakta (
    id INTEGER PRIMARY KEY, waktu TEXT, jenis TEXT, isi TEXT, sumber TEXT,
    sesi_id INTEGER, embedding TEXT, aktif INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS sumber (
    id INTEGER PRIMARY KEY, waktu TEXT, url TEXT, judul TEXT, catatan TEXT, sesi_id INTEGER
);
CREATE TABLE IF NOT EXISTS catatan (
    id INTEGER PRIMARY KEY, waktu TEXT, judul TEXT, isi TEXT, asal TEXT
);
"""


def _sekarang() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _kosinus(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _kata(teks: str) -> set[str]:
    return {k for k in re.findall(r"\w+", teks.lower()) if len(k) > 2}


class Memori:
    def __init__(self, path: str | Path, embed: Callable[[list[str]], list[list[float]] | None] | None = None):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SKEMA)
        self.embed = embed

    # ---------- episodik ----------
    def sesi_baru(self, judul: str = "") -> int:
        cur = self.db.execute("INSERT INTO sesi (mulai, judul) VALUES (?, ?)", (_sekarang(), judul))
        self.db.commit()
        return cur.lastrowid

    def catat_pesan(self, sesi_id: int, peran: str, isi: str, nama_tool: str | None = None) -> None:
        self.db.execute("INSERT INTO pesan (sesi_id, waktu, peran, isi, nama_tool) VALUES (?, ?, ?, ?, ?)",
                        (sesi_id, _sekarang(), peran, isi, nama_tool))
        self.db.commit()

    def pesan_sesi(self, sesi_id: int) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM pesan WHERE sesi_id = ? ORDER BY id", (sesi_id,)).fetchall()

    def nilai_sesi(self, sesi_id: int, rating: int) -> None:
        self.db.execute("UPDATE sesi SET rating = ? WHERE id = ?", (rating, sesi_id))
        self.db.commit()

    def set_ringkasan(self, sesi_id: int, ringkasan: str, judul: str | None = None) -> None:
        if judul:
            self.db.execute("UPDATE sesi SET ringkasan = ?, judul = ? WHERE id = ?", (ringkasan, judul, sesi_id))
        else:
            self.db.execute("UPDATE sesi SET ringkasan = ? WHERE id = ?", (ringkasan, sesi_id))
        self.db.commit()

    def sesi_terakhir(self, n: int = 10, hanya_berringkasan: bool = True) -> list[sqlite3.Row]:
        syarat = "WHERE ringkasan IS NOT NULL AND ringkasan != ''" if hanya_berringkasan else ""
        return self.db.execute(f"SELECT * FROM sesi {syarat} ORDER BY id DESC LIMIT ?", (n,)).fetchall()

    def sesi_dinilai(self, rating: int = 1) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM sesi WHERE rating = ? ORDER BY id", (rating,)).fetchall()

    # ---------- semantik ----------
    def tambah_fakta(self, isi: str, jenis: str = "fakta", sumber: str = "agent",
                     sesi_id: int | None = None) -> int:
        isi = isi.strip()
        if jenis not in JENIS_FAKTA:
            jenis = "fakta"
        ada = self.db.execute("SELECT id FROM fakta WHERE isi = ? AND aktif = 1", (isi,)).fetchone()
        if ada:
            return ada["id"]
        vek = self.embed([isi]) if self.embed else None
        cur = self.db.execute(
            "INSERT INTO fakta (waktu, jenis, isi, sumber, sesi_id, embedding) VALUES (?, ?, ?, ?, ?, ?)",
            (_sekarang(), jenis, isi, sumber, sesi_id, json.dumps(vek[0]) if vek else None))
        self.db.commit()
        return cur.lastrowid

    def nonaktifkan_fakta(self, fakta_id: int) -> None:
        self.db.execute("UPDATE fakta SET aktif = 0 WHERE id = ?", (fakta_id,))
        self.db.commit()

    def fakta(self, jenis: str | None = None, n: int = 1000) -> list[sqlite3.Row]:
        if jenis:
            return self.db.execute("SELECT * FROM fakta WHERE aktif = 1 AND jenis = ? ORDER BY id DESC LIMIT ?",
                                   (jenis, n)).fetchall()
        return self.db.execute("SELECT * FROM fakta WHERE aktif = 1 ORDER BY id DESC LIMIT ?", (n,)).fetchall()

    def cari(self, kueri: str, n: int = 6, jenis: str | None = None) -> list[dict]:
        """Cari fakta paling relevan: kosinus embedding jika ada, jika tidak tumpang-tindih kata."""
        calon = self.fakta(jenis)
        if not calon or not kueri.strip():
            return []
        vek = self.embed([kueri]) if self.embed else None
        kata_q = _kata(kueri)
        hasil = []
        for f in calon:
            if vek and f["embedding"]:
                skor = _kosinus(vek[0], json.loads(f["embedding"]))
            else:
                kf = _kata(f["isi"])
                skor = len(kata_q & kf) / (len(kata_q) or 1)
            if skor > 0:
                hasil.append({"id": f["id"], "jenis": f["jenis"], "isi": f["isi"], "sumber": f["sumber"],
                              "waktu": f["waktu"], "skor": round(skor, 3)})
        hasil.sort(key=lambda d: d["skor"], reverse=True)
        return hasil[:n]

    # ---------- sumber dan catatan ----------
    def tambah_sumber(self, url: str, judul: str = "", catatan: str = "", sesi_id: int | None = None) -> int:
        cur = self.db.execute("INSERT INTO sumber (waktu, url, judul, catatan, sesi_id) VALUES (?, ?, ?, ?, ?)",
                              (_sekarang(), url, judul, catatan, sesi_id))
        self.db.commit()
        return cur.lastrowid

    def sumber(self, n: int = 50) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM sumber ORDER BY id DESC LIMIT ?", (n,)).fetchall()

    def tambah_catatan(self, judul: str, isi: str, asal: str = "agent") -> int:
        cur = self.db.execute("INSERT INTO catatan (waktu, judul, isi, asal) VALUES (?, ?, ?, ?)",
                              (_sekarang(), judul, isi, asal))
        self.db.commit()
        return cur.lastrowid

    def catatan(self, n: int = 20) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM catatan ORDER BY id DESC LIMIT ?", (n,)).fetchall()
