"""Fine-tune LoRA (QLoRA 4-bit) dengan Unsloth, lalu ekspor ke GGUF untuk Ollama.

Butuh GPU NVIDIA (>= 12 GB untuk model 7-14B). Pasang di environment terpisah:
    pip install unsloth
Jalankan:
    python finetune/latih_lora.py --data finetune/data.jsonl --model unsloth/Qwen3-14B
    ollama create riset-saya -f finetune/out/Modelfile
Lalu ganti `llm.model: riset-saya` di config.yaml.

Pakai base model yang sama keluarganya dengan yang dijalankan di Ollama, supaya chat template-nya cocok.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="finetune/data.jsonl")
    ap.add_argument("--model", default="unsloth/Qwen3-14B")
    ap.add_argument("--out", default="finetune/out")
    ap.add_argument("--max-seq", type=int, default=4096)
    ap.add_argument("--epoch", type=float, default=2)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--kuantisasi", default="q4_k_m")
    a = ap.parse_args()

    from datasets import load_dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel

    model, tokenizer = FastLanguageModel.from_pretrained(model_name=a.model, max_seq_length=a.max_seq,
                                                         load_in_4bit=True)
    model = FastLanguageModel.get_peft_model(
        model, r=a.rank, lora_alpha=a.rank, lora_dropout=0,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth")

    ds = load_dataset("json", data_files=a.data, split="train")
    ds = ds.map(lambda ex: {"text": tokenizer.apply_chat_template(ex["messages"], tokenize=False)})

    trainer = SFTTrainer(
        model=model, processing_class=tokenizer, train_dataset=ds,
        args=SFTConfig(dataset_text_field="text", max_seq_length=a.max_seq, per_device_train_batch_size=2,
                       gradient_accumulation_steps=4, num_train_epochs=a.epoch, learning_rate=a.lr,
                       warmup_ratio=0.05, lr_scheduler_type="cosine", logging_steps=5,
                       output_dir=f"{a.out}/ckpt", save_strategy="no", report_to="none"))
    trainer.train()

    out = Path(a.out)
    model.save_pretrained(out / "lora")          # adapter saja (kecil), untuk eksperimen ulang
    tokenizer.save_pretrained(out / "lora")
    model.save_pretrained_gguf(str(out / "gguf"), tokenizer, quantization_method=a.kuantisasi)
    gguf = sorted((out / "gguf").rglob("*.gguf"))
    if gguf:
        (out / "Modelfile").write_text(f"FROM {gguf[-1].resolve()}\n", encoding="utf-8")
        print(f"Selesai. Jalankan: ollama create riset-saya -f {out / 'Modelfile'}")
    else:
        print(f"Selesai, tapi file GGUF tidak ditemukan di {out / 'gguf'}; cek log Unsloth.")


if __name__ == "__main__":
    main()
