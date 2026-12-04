"""Ubah sesi yang ditandai /bagus (dan koreksi) menjadi dataset chat JSONL untuk LoRA.

    python finetune/buat_dataset.py --config config.yaml -o finetune/data.jsonl

Setiap pasangan user -> jawaban akhir menjadi satu contoh. Jika ada /koreksi setelah sebuah jawaban,
koreksi itulah yang dipakai sebagai target (dan sesinya ikut dipakai walau tidak ditandai bagus).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from riset_agent import config  # noqa: E402
from riset_agent.agent import PROMPT_SISTEM  # noqa: E402
from riset_agent.memori import Memori  # noqa: E402

SISTEM = PROMPT_SISTEM.format(tanggal="(tanggal)", konteks_memori="").strip()


def contoh_dari_sesi(pesan) -> list[dict]:
    hasil, user, jawab = [], None, None

    def tutup():
        if user and jawab:
            hasil.append({"messages": [{"role": "system", "content": SISTEM},
                                       {"role": "user", "content": user},
                                       {"role": "assistant", "content": jawab}]})

    for m in pesan:
        if m["peran"] == "user":
            tutup()
            user, jawab = m["isi"], None
        elif m["peran"] == "assistant":
            jawab = m["isi"]
        elif m["peran"] == "koreksi" and user:
            jawab = m["isi"]
    tutup()
    return hasil


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("-o", "--output", default="finetune/data.jsonl")
    a = ap.parse_args(argv)
    memori = Memori(config.muat(a.config)["memori"]["path"])
    bagus = {s["id"] for s in memori.sesi_dinilai(1)}
    jelek = {s["id"] for s in memori.sesi_dinilai(-1)}
    dikoreksi = {r[0] for r in memori.db.execute("SELECT DISTINCT sesi_id FROM pesan WHERE peran = 'koreksi'")}
    contoh = []
    for sid in sorted(bagus | dikoreksi):
        pesan = memori.pesan_sesi(sid)
        if sid in jelek:  # sesi jelek hanya dipakai bagian yang dikoreksi
            pesan = _hanya_dikoreksi(pesan)
        contoh += contoh_dari_sesi(pesan)
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    with open(a.output, "w", encoding="utf-8") as f:
        for c in contoh:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"{len(contoh)} contoh dari {len(bagus | dikoreksi)} sesi -> {a.output}")
    if len(contoh) < 100:
        print("Catatan: di bawah ~100 contoh, LoRA biasanya belum terasa manfaatnya. Kumpulkan lebih banyak dulu.")


def _hanya_dikoreksi(pesan):
    keluar, blok = [], []
    for m in pesan:
        if m["peran"] == "user":
            if any(x["peran"] == "koreksi" for x in blok):
                keluar += blok
            blok = []
        blok.append(m)
    if any(x["peran"] == "koreksi" for x in blok):
        keluar += blok
    return keluar


if __name__ == "__main__":
    main()
