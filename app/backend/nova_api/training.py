"""Small, authenticated LoRA fine-tuning worker for Nova4."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

_lock = threading.Lock()
_state: dict[str, Any] = {
    "status": "idle",
    "progress": 0,
    "message": "Aucun entraînement lancé.",
    "started_at": None,
    "finished_at": None,
    "output_dir": None,
}
_worker: threading.Thread | None = None


def snapshot() -> dict[str, Any]:
    with _lock:
        return dict(_state)


def _set(**values: Any) -> None:
    with _lock:
        _state.update(values)


def validate_jsonl(path: Path) -> int:
    count = 0
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Ligne {line_no} : JSON invalide.") from exc
            messages = row.get("messages") if isinstance(row, dict) else None
            if not isinstance(messages, list) or len(messages) < 2:
                raise ValueError(
                    f"Ligne {line_no} : champ 'messages' requis (au moins 2 messages)."
                )
            roles = [m.get("role") for m in messages if isinstance(m, dict)]
            if len(roles) != len(messages) or not {"user", "assistant"}.issubset(
                set(roles)
            ):
                raise ValueError(
                    f"Ligne {line_no} : chaque exemple doit contenir user et assistant."
                )
            if any(
                not isinstance(m.get("content"), str) or not m["content"].strip()
                for m in messages
            ):
                raise ValueError(
                    f"Ligne {line_no} : contenu de message vide ou invalide."
                )
            count += 1
    if count < 2:
        raise ValueError("Le jeu de données doit contenir au moins 2 exemples.")
    return count


def create_wikipedia_dataset(
    topic: str, max_articles: int, language: str = "fr"
) -> tuple[str, int]:
    """Build a small attributed SFT dataset from Wikipedia article extracts."""
    import requests

    topic = topic.strip()
    if len(topic) < 2 or len(topic) > 160:
        raise ValueError("Le sujet doit contenir entre 2 et 160 caractères.")
    if language not in {"fr", "en"}:
        raise ValueError("Langue Wikipedia non prise en charge.")
    if max_articles < 2 or max_articles > 50:
        raise ValueError("Choisis entre 2 et 50 articles.")
    endpoint = f"https://{language}.wikipedia.org/w/api.php"
    headers = {
        "User-Agent": "NovaIA/1.0 (https://imortalcorpcontact.github.io/Nova4/; contact via site)",
        "Api-User-Agent": "NovaIA/1.0 (https://imortalcorpcontact.github.io/Nova4/)",
    }
    response = requests.get(
        endpoint,
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": topic,
            "gsrnamespace": 0,
            "gsrlimit": max_articles,
            "prop": "extracts|info",
            "explaintext": 1,
            "exchars": 3500,
            "inprop": "url",
        },
        headers=headers,
        timeout=30,
    )
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", {})
    rows = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 999)):
        title = page.get("title", "").strip()
        extract = page.get("extract", "").strip()
        url = (
            page.get("fullurl")
            or f"https://{language}.wikipedia.org/wiki/{requests.utils.quote(title.replace(' ', '_'))}"
        )
        if len(extract) < 250:
            continue
        answer = (
            extract + "\n\nSource : Wikipedia — " + title + " (" + url + "). "
            "Texte adapté depuis Wikipedia, licence CC BY-SA 4.0."
        )
        rows.append(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": "Explique-moi le sujet suivant : " + title + ".",
                    },
                    {"role": "assistant", "content": answer},
                ]
            }
        )
    if len(rows) < 2:
        raise ValueError(
            "Wikipedia n'a pas fourni assez d'articles exploitables pour ce sujet. Essaie un thème plus large."
        )
    temp = __import__("tempfile").NamedTemporaryFile(
        prefix="nova4-wikipedia-",
        suffix=".jsonl",
        delete=False,
        mode="w",
        encoding="utf-8",
    )
    try:
        for row in rows:
            temp.write(json.dumps(row, ensure_ascii=False) + "\n")
        temp.close()
        return temp.name, len(rows)
    except Exception:
        temp.close()
        Path(temp.name).unlink(missing_ok=True)
        raise


def start_training(dataset_path: str, epochs: int, learning_rate: float) -> None:
    global _worker
    with _lock:
        if _state["status"] == "running":
            raise RuntimeError("Un entraînement est déjà en cours.")
        _state.update(
            status="running",
            progress=0,
            message="Préparation du jeu de données…",
            started_at=time.time(),
            finished_at=None,
            output_dir=None,
        )
        _worker = threading.Thread(
            target=_run, args=(dataset_path, epochs, learning_rate), daemon=True
        )
        _worker.start()


def _run(dataset_path: str, epochs: int, learning_rate: float) -> None:
    try:
        import torch
        from peft import (
            LoraConfig,
            TaskType,
            get_peft_model,
            prepare_model_for_kbit_training,
        )
        from transformers import BitsAndBytesConfig
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            Trainer,
            TrainingArguments,
            TrainerCallback,
        )

        if not torch.cuda.is_available():
            raise RuntimeError(
                "Aucun GPU CUDA détecté. Lance le backend sur un serveur NVIDIA CUDA (ex. Colab avec GPU T4)."
            )
        from .engine import engine

        engine.unload()
        model_id = os.getenv("NOVA_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
        output = Path(os.getenv("NOVA_TRAINING_OUTPUT", "checkpoints/web_training"))
        output.mkdir(parents=True, exist_ok=True)
        run_dir = output / time.strftime("run-%Y%m%d-%H%M%S")
        run_dir.mkdir(parents=True, exist_ok=True)
        _set(message="Chargement du modèle de base…")
        tokenizer = AutoTokenizer.from_pretrained(model_id)
        if tokenizer.pad_token is None:
            tokenizer.pad_token = tokenizer.eos_token
        quantization = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
            bnb_4bit_use_double_quant=True,
        )
        model = AutoModelForCausalLM.from_pretrained(
            model_id,
            quantization_config=quantization,
            device_map={"": 0},
            torch_dtype=torch.float16,
            low_cpu_mem_usage=True,
        )
        model.config.use_cache = False
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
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
        _set(message="Tokenisation des exemples…")
        rows = []
        with open(dataset_path, "r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows.append(json.loads(line))

        class JsonlDataset(torch.utils.data.Dataset):
            def __len__(self):
                return len(rows)

            def __getitem__(self, index):
                messages = rows[index]["messages"]
                prompt = tokenizer.apply_chat_template(
                    messages,
                    tokenize=True,
                    add_generation_prompt=False,
                    truncation=True,
                    max_length=1024,
                )
                return {"input_ids": torch.tensor(prompt, dtype=torch.long)}

        class PadCollator:
            def __call__(self, features):
                ids = [f["input_ids"] for f in features]
                batch = torch.nn.utils.rnn.pad_sequence(
                    ids, batch_first=True, padding_value=tokenizer.pad_token_id
                )
                labels = batch.clone()
                labels[batch == tokenizer.pad_token_id] = -100
                return {
                    "input_ids": batch,
                    "attention_mask": (batch != tokenizer.pad_token_id).long(),
                    "labels": labels,
                }

        class Progress(TrainerCallback):
            def on_step_end(self, args, state, control, **kwargs):
                total = max(1, state.max_steps)
                _set(
                    progress=min(99, int(state.global_step / total * 100)),
                    message=f"Entraînement en cours · étape {state.global_step}/{total}",
                )

        args = TrainingArguments(
            output_dir=str(run_dir / "trainer"),
            num_train_epochs=epochs,
            per_device_train_batch_size=1,
            gradient_accumulation_steps=4,
            learning_rate=learning_rate,
            fp16=True,
            logging_steps=1,
            save_strategy="no",
            report_to="none",
            remove_unused_columns=False,
            gradient_checkpointing=True,
        )
        trainer = Trainer(
            model=model,
            args=args,
            train_dataset=JsonlDataset(),
            data_collator=PadCollator(),
            callbacks=[Progress()],
        )
        trainer.train()
        model.save_pretrained(run_dir / "adapter")
        tokenizer.save_pretrained(run_dir / "adapter")
        os.environ["NOVA_ADAPTER_PATH"] = str((run_dir / "adapter").resolve())
        from .engine import engine

        engine.unload()
        _set(
            status="completed",
            progress=100,
            message="Entraînement terminé. L'adaptateur LoRA a été enregistré.",
            finished_at=time.time(),
            output_dir=str(run_dir / "adapter"),
        )
    except Exception as exc:
        _set(status="failed", message=str(exc), finished_at=time.time())
    finally:
        try:
            Path(dataset_path).unlink(missing_ok=True)
        except Exception:
            pass
