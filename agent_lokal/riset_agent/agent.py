"""Loop agent: pertanyaan -> (tool calls)* -> jawaban, dengan memori yang disisipkan setiap giliran."""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Callable

from .llm import LLM
from .memori import JENIS_FAKTA, Memori
from .tools import KotakTools

PROMPT_SISTEM = """Kamu adalah agent riset dan analisis pribadi yang berjalan di komputer pengguna.
Tanggal hari ini: {tanggal}.

Cara kerja:
1. Pahami pertanyaannya. Jika ambigu, tanyakan satu hal paling penting sebelum mulai.
2. Cek memori (cari_memori) bila pertanyaan menyangkut proyek atau riset sebelumnya.
3. Riset: cari_web, lalu baca_url sumber yang paling kredibel (sumber primer, data resmi, paper).
   Jangan menyimpulkan hanya dari cuplikan hasil pencarian.
4. Analisis data dengan jalankan_python (pandas). Angka harus dihitung, bukan ditebak.
5. Catat sumber yang dipakai (simpan_sumber) dan temuan penting (ingat, jenis "temuan").
6. Jawab dalam bahasa pengguna: kesimpulan dulu, lalu bukti, angka, dan rujukan [n].
   Pisahkan dengan jelas mana fakta dari sumber, mana inferensi kamu, dan apa yang belum pasti.
7. Untuk riset panjang, simpan hasilnya dengan tulis_laporan.

Jangan mengarang URL, angka, atau kutipan. Jika tidak menemukan, katakan tidak menemukan.
{konteks_memori}"""

PROMPT_RINGKAS = """Berikut log sesi riset antara pengguna dan agent. Buat JSON (tanpa teks lain) dengan kunci:
- "judul": judul pendek sesi (maks 8 kata)
- "ringkasan": 3-6 kalimat: apa yang diminta, apa yang ditemukan, keputusan, dan yang belum selesai
- "fakta": daftar objek {{"jenis": salah satu {jenis}, "isi": satu kalimat yang berdiri sendiri}}
  hanya untuk hal yang berguna di sesi mendatang (preferensi pengguna, proyek, temuan dengan angka, keputusan,
  pertanyaan terbuka). Maksimal 10. Jangan ulangi fakta yang sudah ada di memori.

LOG:
{log}"""

PROMPT_IMPOR = """Berikut dokumen hasil kerja (misalnya jawaban model lain atau catatan pengguna).
Ambil hal yang perlu diingat untuk riset berikutnya. Kembalikan JSON (tanpa teks lain):
{{"fakta": [{{"jenis": salah satu {jenis}, "isi": "..."}}]}}  maksimal 15.

DOKUMEN:
{isi}"""


def _ambil_json(teks: str) -> dict:
    """Model lokal sering membungkus JSON dengan ``` atau kalimat; ambil objek JSON pertama yang utuh."""
    m = re.search(r"\{.*\}", teks, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


class Agent:
    def __init__(self, cfg: dict, llm: LLM, memori: Memori, konfirmasi: Callable[[str], bool] | None = None,
                 saat_tool: Callable[[str, str], None] | None = None):
        self.cfg = cfg
        self.llm = llm
        self.memori = memori
        self.sesi_id = memori.sesi_baru()
        self.tools = KotakTools(cfg, memori, self.sesi_id, konfirmasi)
        self.saat_tool = saat_tool
        self.riwayat: list[dict] = []

    def _sistem(self, pertanyaan: str) -> dict:
        n = self.cfg["memori"].get("fakta_per_giliran", 6)
        relevan = self.memori.cari(pertanyaan, n=n)
        profil = self.memori.fakta("profil", n=10)
        baris = [f"- [profil] {f['isi']}" for f in profil]
        baris += [f"- [{f['jenis']}] {f['isi']}" for f in relevan if f["jenis"] != "profil"]
        konteks = ("\nYang kamu ingat dari sesi sebelumnya (bisa usang, verifikasi bila penting):\n"
                   + "\n".join(baris)) if baris else ""
        return {"role": "system", "content": PROMPT_SISTEM.format(tanggal=date.today().isoformat(),
                                                                  konteks_memori=konteks)}

    def tanya(self, pertanyaan: str) -> str:
        self.memori.catat_pesan(self.sesi_id, "user", pertanyaan)
        self.riwayat.append({"role": "user", "content": pertanyaan})
        maks = self.cfg["agent"].get("maks_langkah", 12)
        for langkah in range(maks + 1):
            pesan = [self._sistem(pertanyaan)] + self.riwayat
            # Langkah terakhir tanpa tools: paksa model menjawab dengan yang sudah dikumpulkan.
            msg = self.llm.chat(pesan, tools=self.tools.skema if langkah < maks else None)
            panggilan = msg.get("tool_calls") or []
            if not panggilan:
                jawaban = msg.get("content") or "(model tidak memberi jawaban)"
                self.riwayat.append({"role": "assistant", "content": jawaban})
                self.memori.catat_pesan(self.sesi_id, "assistant", jawaban)
                return jawaban
            self.riwayat.append({"role": "assistant", "content": msg.get("content") or "",
                                 "tool_calls": panggilan})
            for p in panggilan:
                nama = p["function"]["name"]
                argumen = p["function"].get("arguments") or "{}"
                if self.saat_tool:
                    self.saat_tool(nama, argumen if isinstance(argumen, str) else json.dumps(argumen))
                hasil = self.tools.jalankan(nama, argumen)
                self.memori.catat_pesan(self.sesi_id, "tool", f"{nama}({argumen}) -> {hasil[:2000]}", nama)
                self.riwayat.append({"role": "tool", "tool_call_id": p.get("id", nama), "name": nama,
                                     "content": hasil})
        return "(batas langkah tercapai)"

    def koreksi(self, teks: str) -> None:
        """Jawaban yang seharusnya; dipakai sebagai data fine-tuning menggantikan jawaban terakhir."""
        self.memori.catat_pesan(self.sesi_id, "koreksi", teks)

    def tutup(self) -> dict:
        """Ringkas sesi dan simpan fakta baru. Dipanggil saat keluar atau /simpan."""
        log = [f"{m['peran'].upper()}: {m['isi'][:1500]}" for m in self.memori.pesan_sesi(self.sesi_id)
               if m["peran"] in ("user", "assistant", "koreksi")]
        if not log:
            return {}
        teks = self.llm.chat([{"role": "user", "content": PROMPT_RINGKAS.format(
            jenis=", ".join(JENIS_FAKTA), log="\n\n".join(log)[-20000:])}])["content"]
        data = _ambil_json(teks)
        if data.get("ringkasan"):
            self.memori.set_ringkasan(self.sesi_id, data["ringkasan"], data.get("judul"))
        for f in data.get("fakta", []) or []:
            if isinstance(f, dict) and f.get("isi"):
                self.memori.tambah_fakta(f["isi"], f.get("jenis", "fakta"), "ringkasan", self.sesi_id)
        return data


def impor_dokumen(llm: LLM, memori: Memori, judul: str, isi: str, asal: str = "claude") -> int:
    """Masukkan hasil kerja dari luar (misal jawaban Claude) ke memori: sebagai catatan + fakta tersaring."""
    memori.tambah_catatan(judul, isi, asal)
    teks = llm.chat([{"role": "user", "content": PROMPT_IMPOR.format(
        jenis=", ".join(JENIS_FAKTA), isi=isi[:30000])}])["content"]
    n = 0
    for f in _ambil_json(teks).get("fakta", []) or []:
        if isinstance(f, dict) and f.get("isi"):
            memori.tambah_fakta(f["isi"], f.get("jenis", "fakta"), asal)
            n += 1
    return n
