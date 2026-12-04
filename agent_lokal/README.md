# Agent riset lokal

Agent riset dan analisis yang berjalan di komputer sendiri dengan model open source. Memorinya bisa
di-dump untuk Claude, dan hasil kerja Claude bisa diimpor kembali.

```
┌──────────────── komputer Anda ────────────────┐
│  Ollama (Qwen3 / Gemma / Mistral / hasil LoRA) │
│        ↕                                       │
│  agent loop ── tools: cari_web, baca_url,      │
│        │       baca_file (pdf/csv/xlsx),       │
│        │       jalankan_python, tulis_laporan  │
│        ↕                                       │
│  memori SQLite: fakta + embedding, ringkasan   │
│  sesi, sumber, catatan, rating (data latih)    │
└────────┬──────────────────────────┬────────────┘
   riset-export (Markdown)     riset-mcp (MCP server)
         ↓                          ↓
   tempel ke Claude           Claude Code / Desktop baca-tulis langsung
         └──── hasil Claude ── /impor ──→ memori
```

## 1. Pasang

```bash
# Ollama: https://ollama.com/download
ollama pull qwen3:14b          # pilih sesuai tabel di bawah
ollama pull nomic-embed-text   # embedding untuk pencarian memori

cd agent_lokal
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[analisis,mcp]"
```

Pilih model sesuai perangkat, lalu ubah `llm.model` di `config.yaml`:

| Perangkat | Model Ollama | Catatan |
|---|---|---|
| CPU saja / VRAM 8 GB | `qwen3:8b` | cukup untuk tool calling dasar |
| VRAM 12–16 GB | `qwen3:14b` (bawaan) | titik seimbang untuk riset |
| VRAM 24 GB | `qwen3:30b-a3b` atau `qwen3:32b` | 30b-a3b (MoE) jauh lebih cepat |
| Mac 32–64 GB+ | `qwen3:30b-a3b`, `qwen3:32b` | memori bersama, jalan lancar |

Model lain yang mendukung tool calling juga bisa dipakai (Gemma, Mistral Small, Llama). Cek versi
terbaru di [ollama.com/library](https://ollama.com/library). Untuk riset panjang, naikkan context window
Ollama (bawaan 4096 token terlalu kecil):

```bash
OLLAMA_CONTEXT_LENGTH=32768 ollama serve
```

## 2. Pakai

```bash
riset            # atau: python -m riset_agent
```

```
Anda> /profil Saya analis keuangan, fokus emiten tambang di BEI. Suka jawaban dengan tabel.
Anda> Bandingkan margin laba bersih ANTM, INCO, dan MDKA 3 tahun terakhir dari laporan resmi.
  · cari_web {"kueri": "ANTM laporan keuangan tahunan 2025 laba bersih"}
  · baca_url {"url": "https://..."}
  · jalankan_python {...}          ← ditanya dulu sebelum dijalankan
Agent> ...
Anda> /bagus
Anda> /keluar                      ← sesi diringkas, fakta penting disimpan
```

Taruh data sendiri (PDF, CSV, Excel) di `workspace/`. Agent hanya bisa membaca dan menulis di sana.
Laporan tersimpan di `workspace/laporan/`.

Perintah: `/bagus`, `/jelek`, `/koreksi <teks>`, `/ingat`, `/profil`, `/memori <kueri>`,
`/impor <file>`, `/dump [topik]`, `/simpan`, `/keluar`, `/bantuan`.

## 3. Bekerja bersama Claude

**Cara A: dump Markdown** (berlaku untuk claude.ai, Projects, API)

```bash
riset-export                          # semua -> data/dump_memori_<waktu>.md
riset-export --topik "nikel"          # hanya yang relevan
```

Tempel file itu ke chat atau taruh di Knowledge sebuah Claude Project. Dump sudah meminta Claude menutup
jawabannya dengan bagian `## Untuk memori agent`. Simpan jawaban itu ke file, lalu di agent jalankan
`/impor jawaban.md`. Hasil Claude masuk ke memori, dan agent lokal ikut "tahu" di sesi berikutnya.

**Cara B: MCP server** (Claude Code atau Claude Desktop di komputer yang sama)

```bash
claude mcp add memori-riset -- riset-mcp --config /path/lengkap/agent_lokal/config.yaml
```

Claude Desktop: tambahkan ke `claude_desktop_config.json`:

```json
{"mcpServers": {"memori-riset": {"command": "/path/.venv/bin/riset-mcp",
  "args": ["--config", "/path/lengkap/agent_lokal/config.yaml"]}}}
```

Claude lalu bisa memanggil `dump_memori`, `cari_memori`, `ringkasan_sesi`, `tambah_fakta`, dan
`tambah_catatan` langsung. Alirannya dua arah tanpa copy-paste.

Pembagian kerja yang disarankan: agent lokal mengerjakan pencarian, membaca banyak sumber, dan
menghitung angka (murah dan privat). Claude dipakai untuk sintesis sulit, review metodologi, dan menulis
laporan final dari dump.

## 4. Fine-tuning (setelah data cukup)

Personalisasi terbesar datang dari memori dan prompt. Fine-tuning baru berguna setelah ada
**±100–500 contoh** yang Anda nilai.

1. Selama memakai agent, tandai sesi yang bagus dengan `/bagus`. Kalau jawabannya kurang tepat, tulis
   `/koreksi <jawaban yang seharusnya>`.
2. Buat dataset:
   ```bash
   python finetune/buat_dataset.py -o finetune/data.jsonl
   ```
3. Latih LoRA (GPU NVIDIA; environment terpisah dengan `pip install unsloth`):
   ```bash
   python finetune/latih_lora.py --data finetune/data.jsonl --model unsloth/Qwen3-14B
   ollama create riset-saya -f finetune/out/Modelfile
   ```
   Agar tool calling tetap jalan, salin baris `TEMPLATE` dari `ollama show qwen3:14b --modelfile` ke
   `finetune/out/Modelfile` sebelum `ollama create`.
4. Ganti `llm.model: riset-saya` di `config.yaml`, lalu bandingkan dengan model dasar pada beberapa
   pertanyaan yang sama sebelum memakainya.

Di Mac, pakai `mlx-lm` (`mlx_lm.lora`) sebagai pengganti Unsloth. Format `data.jsonl` sama.

Kalau ingin memakai jawaban Claude sebagai data latih, baca dulu ketentuan penggunaan Anthropic, karena
ada batasan untuk melatih model dari output-nya. Dataset dari `buat_dataset.py` hanya berisi jawaban model
lokal dan koreksi Anda sendiri.

## Keamanan

- `jalankan_python` menjalankan kode buatan model **tanpa sandbox** dengan hak akses user Anda. Biarkan
  `konfirmasi_python: true`, atau jalankan agent di VM/container.
- Halaman web bisa berisi instruksi tersembunyi (prompt injection). Jangan beri agent akses ke data atau
  kredensial yang tidak perlu.
- Semua data tetap lokal (`data/memori.db`), kecuali yang Anda dump atau buka lewat MCP ke Claude.

## Tes

```bash
pip install -e ".[test]" && pytest
```
