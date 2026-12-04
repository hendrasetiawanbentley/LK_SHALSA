"""Dump memori ke satu file Markdown untuk ditempel ke Claude (atau model frontier lain).

    riset-export                         # semua, ke data/dump_memori_<tanggal>.md
    riset-export --topik "harga nikel"   # hanya yang relevan dengan topik
    riset-export --maks-karakter 40000
"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

from . import config
from .llm import LLM
from .memori import Memori

PEMBUKA = """# Dump memori agent riset lokal

> Dokumen ini dibuat otomatis oleh agent riset lokal milik saya (model open source di komputer saya).
> Isinya: profil saya, proyek aktif, temuan, keputusan, dan pertanyaan terbuka dari sesi-sesi riset.
> Fakta bisa usang; tanggal tercantum di setiap baris. Gunakan sebagai konteks, verifikasi angka penting.
>
> Bila kamu menghasilkan temuan atau keputusan baru, tutup jawabanmu dengan bagian
> `## Untuk memori agent` berisi poin-poin satu kalimat, agar bisa saya impor kembali.

Dibuat: {waktu}{topik}
"""

JUDUL_JENIS = [
    ("profil", "Tentang saya"),
    ("proyek", "Proyek aktif"),
    ("keputusan", "Keputusan"),
    ("temuan", "Temuan riset"),
    ("fakta", "Fakta lain"),
    ("pertanyaan", "Pertanyaan terbuka"),
]


def buat_dump(memori: Memori, topik: str | None = None, maks_karakter: int = 60000,
              n_sesi: int = 15, n_sumber: int = 40) -> str:
    bagian = [PEMBUKA.format(waktu=datetime.now().strftime("%Y-%m-%d %H:%M"),
                             topik=f" · topik: **{topik}**" if topik else "")]

    if topik:
        relevan = {f["id"] for f in memori.cari(topik, n=80)}
    for jenis, judul in JUDUL_JENIS:
        semua = memori.fakta(jenis)
        if topik and jenis != "profil":
            semua = [f for f in semua if f["id"] in relevan]
        if semua:
            bagian.append(f"## {judul}\n" + "\n".join(f"- ({f['waktu'][:10]}) {f['isi']}" for f in semua))

    sesi = memori.sesi_terakhir(n_sesi)
    if sesi:
        bagian.append("## Ringkasan sesi terakhir\n" + "\n\n".join(
            f"**{s['mulai'][:10]} · {s['judul'] or 'tanpa judul'}**\n{s['ringkasan']}" for s in sesi))

    catatan = memori.catatan(5)
    if catatan:
        bagian.append("## Catatan dan laporan terbaru\n" + "\n\n".join(
            f"### {c['judul']} ({c['waktu'][:10]}, {c['asal']})\n{c['isi'][:3000]}" for c in catatan))

    sumber = memori.sumber(n_sumber)
    if sumber:
        bagian.append("## Sumber yang pernah dipakai\n" + "\n".join(
            f"- {s['judul'] or s['url']} — {s['url']}" + (f" ({s['catatan']})" if s["catatan"] else "")
            for s in sumber))

    teks = "\n\n".join(bagian) + "\n"
    if len(teks) > maks_karakter:
        teks = teks[:maks_karakter] + "\n\n_[dipotong karena batas ukuran; pakai --topik untuk fokus]_\n"
    return teks


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Dump memori agent ke Markdown untuk Claude")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--topik")
    ap.add_argument("--maks-karakter", type=int, default=60000)
    ap.add_argument("-o", "--output")
    a = ap.parse_args(argv)
    cfg = config.muat(a.config)
    # Embedding hanya perlu bila memfilter per topik.
    embed = LLM.dari_config(cfg).embed if a.topik else None
    memori = Memori(cfg["memori"]["path"], embed)
    teks = buat_dump(memori, a.topik, a.maks_karakter)
    out = Path(a.output) if a.output else Path(cfg["memori"]["path"]).parent / \
        f"dump_memori_{datetime.now():%Y%m%d_%H%M}.md"
    out.write_text(teks, encoding="utf-8")
    print(f"Dump ditulis ke {out} ({len(teks):,} karakter, ~{len(teks) // 4:,} token)")


if __name__ == "__main__":
    main()
