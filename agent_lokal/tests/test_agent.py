import json
import sys
from pathlib import Path

import pytest

AKAR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AKAR))
sys.path.insert(0, str(AKAR / "finetune"))

from riset_agent import config  # noqa: E402
from riset_agent.agent import Agent, _ambil_json, impor_dokumen  # noqa: E402
from riset_agent.export import buat_dump  # noqa: E402
from riset_agent.llm import buang_think  # noqa: E402
from riset_agent.memori import Memori  # noqa: E402
from riset_agent.tools import KotakTools  # noqa: E402


class LLMPalsu:
    """Memutar ulang daftar jawaban yang sudah ditentukan."""

    def __init__(self, jawaban):
        self.jawaban = list(jawaban)
        self.diterima = []

    def chat(self, messages, tools=None):
        self.diterima.append((messages, tools))
        return self.jawaban.pop(0)


def panggil(nama, **args):
    return {"content": "", "tool_calls": [{"id": f"c-{nama}", "type": "function",
                                           "function": {"name": nama, "arguments": json.dumps(args)}}]}


@pytest.fixture
def cfg(tmp_path):
    c = config.muat(tmp_path / "tidak_ada.yaml")
    c["agent"]["workspace"] = str(tmp_path / "ws")
    c["tools"]["konfirmasi_python"] = False
    return c


def test_memori_cari_tanpa_embedding():
    m = Memori(":memory:")
    m.tambah_fakta("Harga nikel LME turun 12% sepanjang 2025", "temuan")
    m.tambah_fakta("Pengguna lebih suka jawaban dalam tabel", "profil")
    hasil = m.cari("berapa penurunan harga nikel?")
    assert hasil[0]["isi"].startswith("Harga nikel")
    # fakta identik tidak diduplikasi
    assert m.tambah_fakta("Pengguna lebih suka jawaban dalam tabel", "profil") == 2


def test_memori_cari_dengan_embedding():
    vektor = {"apel": [1.0, 0.0], "jeruk": [0.0, 1.0]}

    def embed(teks):
        return [vektor["apel"] if "apel" in t else vektor["jeruk"] for t in teks]

    m = Memori(":memory:", embed)
    m.tambah_fakta("tentang apel merah")
    m.tambah_fakta("tentang jeruk")
    assert m.cari("apel")[0]["isi"] == "tentang apel merah"


def test_loop_agent_dengan_tool_dan_memori(cfg):
    memori = Memori(":memory:")
    memori.tambah_fakta("Pengguna analis saham sektor tambang", "profil")
    llm = LLMPalsu([
        panggil("jalankan_python", kode="print(sum([1, 2, 3]))"),
        panggil("ingat", isi="Total contoh adalah 6", jenis="temuan"),
        {"content": "Totalnya 6."},
    ])
    agent = Agent(cfg, llm, memori)
    assert agent.tanya("berapa 1+2+3?") == "Totalnya 6."
    # profil masuk ke prompt sistem
    assert "analis saham" in llm.diterima[0][0][0]["content"]
    # hasil python dikembalikan ke model
    hasil_tool = [m for m in llm.diterima[1][0] if m["role"] == "tool"]
    assert "6" in hasil_tool[0]["content"]
    assert memori.cari("total contoh")[0]["jenis"] == "temuan"


def test_batas_langkah_memaksa_jawaban(cfg):
    cfg["agent"]["maks_langkah"] = 1
    llm = LLMPalsu([panggil("cari_memori", kueri="x"), {"content": "jawaban akhir"}])
    agent = Agent(cfg, llm, Memori(":memory:"))
    assert agent.tanya("q") == "jawaban akhir"
    assert llm.diterima[-1][1] is None  # langkah terakhir tanpa tools


def test_tool_tidak_bisa_keluar_workspace(cfg):
    t = KotakTools(cfg, Memori(":memory:"), 1)
    assert "ERROR" in t.jalankan("baca_file", {"path": "../../etc/passwd"})
    assert "ERROR" in t.jalankan("tidak_ada", {})
    assert "ERROR" in t.jalankan("baca_file", "{bukan json")


def test_baca_csv_dan_laporan(cfg):
    t = KotakTools(cfg, Memori(":memory:"), 1)
    (Path(cfg["agent"]["workspace"]) / "data.csv").write_text("a,b\n1,2\n3,4\n")
    assert "2 baris x 2 kolom" in t.jalankan("baca_file", {"path": "data.csv"})
    assert "laporan/" in t.jalankan("tulis_laporan", {"judul": "Uji Coba", "isi": "isi"})
    assert "data.csv" in t.jalankan("daftar_file", {})


def test_tutup_sesi_ringkasan_dan_dump(cfg):
    memori = Memori(":memory:")
    llm = LLMPalsu([
        {"content": "Inflasi Indonesia 2025 sekitar 2%."},
        {"content": "```json\n" + json.dumps({
            "judul": "Inflasi Indonesia", "ringkasan": "Membahas inflasi.",
            "fakta": [{"jenis": "temuan", "isi": "Inflasi Indonesia 2025 sekitar 2%"},
                      {"jenis": "pertanyaan", "isi": "Bagaimana proyeksi 2026?"}]}) + "\n```"},
    ])
    agent = Agent(cfg, llm, memori)
    agent.tanya("inflasi?")
    memori.tambah_sumber("https://bps.go.id", "BPS")
    data = agent.tutup()
    assert data["judul"] == "Inflasi Indonesia"
    dump = buat_dump(memori)
    for potongan in ("## Temuan riset", "## Pertanyaan terbuka", "Membahas inflasi", "https://bps.go.id"):
        assert potongan in dump
    # dump per topik hanya memuat yang relevan
    assert "proyeksi" not in buat_dump(memori, topik="inflasi 2025 sekitar")


def test_impor_dokumen_claude():
    memori = Memori(":memory:")
    llm = LLMPalsu([{"content": '{"fakta": [{"jenis": "keputusan", "isi": "Fokus ke emiten nikel"}]}'}])
    assert impor_dokumen(llm, memori, "hasil claude", "## Untuk memori agent\n- Fokus ke emiten nikel") == 1
    assert memori.catatan(1)[0]["asal"] == "claude"


def test_dataset_finetune_pakai_koreksi(tmp_path):
    import buat_dataset

    db = tmp_path / "m.db"
    m = Memori(db)
    s1 = m.sesi_baru()
    m.catat_pesan(s1, "user", "tanya A")
    m.catat_pesan(s1, "assistant", "jawab A")
    m.nilai_sesi(s1, 1)
    s2 = m.sesi_baru()
    m.catat_pesan(s2, "user", "tanya B")
    m.catat_pesan(s2, "assistant", "jawab B salah")
    m.catat_pesan(s2, "koreksi", "jawab B benar")
    m.catat_pesan(s2, "user", "tanya C")
    m.catat_pesan(s2, "assistant", "jawab C jelek")
    m.nilai_sesi(s2, -1)
    cfgp = tmp_path / "c.yaml"
    cfgp.write_text(f"memori:\n  path: {db}\n")
    out = tmp_path / "d.jsonl"
    buat_dataset.main(["--config", str(cfgp), "-o", str(out)])
    contoh = [json.loads(b) for b in out.read_text().splitlines()]
    target = [c["messages"][-1]["content"] for c in contoh]
    assert target == ["jawab A", "jawab B benar"]


def test_util():
    assert buang_think("<think>a\nb</think>\nhalo") == "halo"
    assert _ambil_json("ini dia: {\"a\": 1} selesai") == {"a": 1}
    assert _ambil_json("tidak ada json") == {}


def test_mcp_server_terdaftar():
    pytest.importorskip("mcp")
    from riset_agent.mcp_server import buat_server

    assert buat_server(Memori(":memory:")) is not None
