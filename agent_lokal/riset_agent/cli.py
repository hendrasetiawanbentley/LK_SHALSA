"""Antarmuka chat di terminal.

    riset                    # mulai sesi
    riset --config lain.yaml
"""
from __future__ import annotations

import argparse
from pathlib import Path

from . import config
from .agent import Agent, impor_dokumen
from .export import buat_dump
from .llm import LLM
from .memori import Memori

BANTUAN = """Perintah:
  /bagus            tandai sesi ini bagus (masuk data fine-tuning)
  /jelek            tandai sesi ini jelek
  /koreksi <teks>   jawaban yang seharusnya untuk pertanyaan terakhir
  /ingat <teks>     simpan fakta ke memori (jenis: fakta)
  /profil <teks>    simpan fakta tentang diri Anda
  /memori <kueri>   cari di memori
  /impor <file>     masukkan file hasil kerja Claude ke memori
  /dump [topik]     tulis dump memori untuk Claude
  /simpan           ringkas sesi sekarang dan mulai sesi baru
  /keluar           ringkas sesi lalu keluar
Pesan multi-baris: awali dengan \"\"\" dan akhiri dengan \"\"\" di baris sendiri."""


def _konfirmasi(kode: str) -> bool:
    print("\n--- model ingin menjalankan Python ---\n" + kode + "\n--------------------------------------")
    return input("Jalankan? [y/N] ").strip().lower() in ("y", "ya")


def _baca_masukan() -> str:
    baris = input("\nAnda> ")
    if baris.strip() != '"""':
        return baris
    isi = []
    while (b := input()) != '"""':
        isi.append(b)
    return "\n".join(isi)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Agent riset lokal")
    ap.add_argument("--config", default="config.yaml")
    a = ap.parse_args(argv)
    cfg = config.muat(a.config)
    llm = LLM.dari_config(cfg)
    memori = Memori(cfg["memori"]["path"], llm.embed)

    def baru() -> Agent:
        return Agent(cfg, llm, memori, konfirmasi=_konfirmasi,
                     saat_tool=lambda n, arg: print(f"  · {n} {arg[:120]}"))

    agent = baru()
    print(f"Agent riset · model {llm.model} · memori {cfg['memori']['path']}\nKetik /bantuan untuk perintah.")
    while True:
        try:
            teks = _baca_masukan().strip()
        except (EOFError, KeyboardInterrupt):
            teks = "/keluar"
        if not teks:
            continue
        perintah, _, sisa = teks.partition(" ")
        if perintah in ("/keluar", "/exit", "/simpan"):
            print("Meringkas sesi...")
            try:
                data = agent.tutup()
                if data.get("judul"):
                    print(f"Disimpan: {data['judul']} ({len(data.get('fakta', []))} fakta baru)")
            except Exception as e:  # noqa: BLE001
                print(f"Gagal meringkas: {e}")
            if perintah == "/simpan":
                agent = baru()
                continue
            break
        elif perintah == "/bantuan":
            print(BANTUAN)
        elif perintah == "/bagus":
            memori.nilai_sesi(agent.sesi_id, 1)
            print("Sesi ditandai bagus.")
        elif perintah == "/jelek":
            memori.nilai_sesi(agent.sesi_id, -1)
            print("Sesi ditandai jelek.")
        elif perintah == "/koreksi":
            agent.koreksi(sisa)
            print("Koreksi dicatat.")
        elif perintah in ("/ingat", "/profil"):
            memori.tambah_fakta(sisa, "profil" if perintah == "/profil" else "fakta", "pengguna", agent.sesi_id)
            print("Diingat.")
        elif perintah == "/memori":
            for h in memori.cari(sisa, n=10):
                print(f"  [{h['skor']}] ({h['jenis']}) {h['isi']}")
        elif perintah == "/impor":
            p = Path(sisa).expanduser()
            if not p.exists():
                print(f"File tidak ada: {p}")
                continue
            n = impor_dokumen(llm, memori, p.stem, p.read_text(encoding="utf-8"))
            print(f"Diimpor sebagai catatan, {n} fakta diekstrak.")
        elif perintah == "/dump":
            out = Path(cfg["memori"]["path"]).parent / "dump_memori.md"
            out.write_text(buat_dump(memori, sisa or None), encoding="utf-8")
            print(f"Dump ditulis ke {out}")
        else:
            try:
                print("\nAgent> " + agent.tanya(teks))
            except Exception as e:  # noqa: BLE001 - jangan matikan sesi karena satu kegagalan server
                print(f"ERROR: {e}")


if __name__ == "__main__":
    main()
