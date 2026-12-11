"""Local-only Nova4 LoRA trainer. Run on the user's own computer."""

from __future__ import annotations
import os, threading, time
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="Nova4 Local Trainer")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://imortalcorpcontact.github.io",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
_lock = threading.Lock()
_state = {
    "status": "idle",
    "progress": 0,
    "message": "En attente",
    "examples": 0,
    "started_at": None,
    "finished_at": None,
}


class TrainRequest(BaseModel):
    examples: list[dict] = Field(min_length=2, max_length=5000)
    epochs: int = Field(default=2, ge=1, le=3)
    learning_rate: float = Field(default=0.00002, gt=0.000001, le=0.0001)


def snapshot():
    with _lock:
        return dict(_state)


def worker(rows, epochs, lr):
    try:
        import torch

        cuda = torch.cuda.is_available()
        device_label = torch.cuda.get_device_name(0) if cuda else "CPU"
        with _lock:
            _state.update(
                message=f"Matériel local détecté : {device_label}", progress=1
            )
        from transformers import (
            AutoTokenizer,
            AutoModelForCausalLM,
            BitsAndBytesConfig,
            Trainer,
            TrainingArguments,
            TrainerCallback,
        )
        from peft import (
            LoraConfig,
            TaskType,
            get_peft_model,
            prepare_model_for_kbit_training,
        )

        model_id = os.getenv("NOVA_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
        output = (
            Path.home() / ".nova4" / "adapters" / time.strftime("local-%Y%m%d-%H%M%S")
        )
        output.mkdir(parents=True, exist_ok=True)
        with _lock:
            _state.update(message="Chargement du modèle de base local…", progress=2)
        tok = AutoTokenizer.from_pretrained(model_id)
        if tok.pad_token is None:
            tok.pad_token = tok.eos_token
        if cuda:
            quant = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.float16,
                bnb_4bit_use_double_quant=True,
            )
            model = AutoModelForCausalLM.from_pretrained(
                model_id, quantization_config=quant, device_map="auto"
            )
            model = prepare_model_for_kbit_training(
                model, use_gradient_checkpointing=True
            )
        else:
            model = AutoModelForCausalLM.from_pretrained(
                model_id, torch_dtype=torch.float32, low_cpu_mem_usage=True
            )
            model.gradient_checkpointing_enable()
        model.config.use_cache = False
        model = get_peft_model(
            model,
            LoraConfig(
                task_type=TaskType.CAUSAL_LM,
                r=8,
                lora_alpha=16,
                lora_dropout=0.05,
                target_modules=[
                    "q_proj",
                    "k_proj",
                    "v_proj",
                    "o_proj",
                    "gate_proj",
                    "up_proj",
                    "down_proj",
                ],
            ),
        )
        encoded = []
        for row in rows:
            messages = row.get("messages", [])
            if (
                not isinstance(messages, list)
                or not any(m.get("role") == "user" for m in messages)
                or not any(m.get("role") == "assistant" for m in messages)
            ):
                continue
            user_messages = [m for m in messages if m.get("role") == "user"]
            assistant_messages = [m for m in messages if m.get("role") == "assistant"]
            if not user_messages or not assistant_messages:
                continue
            prompt_messages = [m for m in messages if m.get("role") != "assistant"]
            prompt_ids = tok.apply_chat_template(
                prompt_messages,
                tokenize=True,
                add_generation_prompt=True,
                truncation=True,
                max_length=1024,
            )
            full_ids = tok.apply_chat_template(
                messages,
                tokenize=True,
                add_generation_prompt=False,
                truncation=True,
                max_length=1024,
            )
            prefix_len = 0
            for left, right in zip(prompt_ids, full_ids):
                if left != right:
                    break
                prefix_len += 1
            if len(full_ids) - prefix_len > 1:
                labels = list(full_ids)
                labels[:prefix_len] = [-100] * prefix_len
                encoded.append(
                    (
                        torch.tensor(full_ids, dtype=torch.long),
                        torch.tensor(labels, dtype=torch.long),
                    )
                )
        if len(encoded) < 2:
            raise RuntimeError("Moins de deux exemples valides après filtrage.")

        class Dataset(torch.utils.data.Dataset):
            def __len__(self):
                return len(encoded)

            def __getitem__(self, i):
                return {"input_ids": encoded[i][0], "labels": encoded[i][1]}

        class Collator:
            def __call__(self, features):
                batch = torch.nn.utils.rnn.pad_sequence(
                    [x["input_ids"] for x in features],
                    batch_first=True,
                    padding_value=tok.pad_token_id,
                )
                labels = torch.nn.utils.rnn.pad_sequence(
                    [x["labels"] for x in features],
                    batch_first=True,
                    padding_value=-100,
                )
                return {
                    "input_ids": batch,
                    "attention_mask": (batch != tok.pad_token_id).long(),
                    "labels": labels,
                }

        class Progress(TrainerCallback):
            def on_step_end(self, args, state, control, **kwargs):
                with _lock:
                    _state.update(
                        progress=min(
                            98, int(state.global_step / max(1, state.max_steps) * 100)
                        ),
                        message=f"Entraînement local · {state.global_step}/{state.max_steps}",
                    )

        args = TrainingArguments(
            output_dir=str(output / "tmp"),
            num_train_epochs=epochs,
            per_device_train_batch_size=1,
            gradient_accumulation_steps=8,
            learning_rate=lr,
            fp16=cuda,
            use_cpu=not cuda,
            logging_steps=1,
            save_strategy="no",
            report_to="none",
            remove_unused_columns=False,
            gradient_checkpointing=True,
        )
        Trainer(
            model=model,
            args=args,
            train_dataset=Dataset(),
            data_collator=Collator(),
            callbacks=[Progress()],
        ).train()
        model.save_pretrained(output)
        tok.save_pretrained(output)
        with _lock:
            _state.update(
                status="completed",
                progress=100,
                message=f"Adaptateur personnel enregistré localement : {output}",
                finished_at=time.time(),
            )
    except Exception as exc:
        with _lock:
            _state.update(status="failed", message=str(exc), finished_at=time.time())


@app.get("/health")
def health():
    try:
        import torch

        cuda = torch.cuda.is_available()
        gpu = torch.cuda.get_device_name(0) if cuda else None
    except Exception:
        cuda = False
        gpu = None
    return {
        "status": "ok",
        "local_only": True,
        "cuda_available": cuda,
        "gpu": gpu,
        "device": "cuda" if cuda else "cpu",
        "training": snapshot(),
    }


@app.get("/status")
def status():
    return snapshot()


@app.post("/train")
def train(req: TrainRequest):
    with _lock:
        if _state["status"] == "running":
            raise HTTPException(409, "Un entraînement local est déjà en cours.")
        _state.update(
            status="running",
            progress=0,
            message="Démarrage local…",
            examples=len(req.examples),
            started_at=time.time(),
            finished_at=None,
        )
    threading.Thread(
        target=worker, args=(req.examples, req.epochs, req.learning_rate), daemon=True
    ).start()
    return {"status": "started", "examples": len(req.examples), "location": "local"}
