"""Lazy Qwen + optional PEFT inference engine."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

SYSTEM_PROMPT = """Tu es Nova, un assistant francophone utile, rigoureux et honnête.
Tu es développé par Imortal Corp et basé sur Qwen2.5-1.5B-Instruct.
Réponds clairement en français. N'invente pas de faits. Si tu ignores une information, dis-le.
"""

class ModelUnavailable(RuntimeError):
    pass

class NovaEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None
        self._tokenizer: Any = None
        self._device: str | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None and self._tokenizer is not None

    def load(self) -> None:
        if self.loaded:
            return
        with self._lock:
            if self.loaded:
                return
            try:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer
            except Exception as exc:
                raise ModelUnavailable("Dépendances IA absentes. Installe requirements.txt.") from exc

            model_id = os.getenv("NOVA_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
            requested = os.getenv("NOVA_DEVICE", "auto").lower()
            if requested == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            elif requested in {"cpu", "cuda"}:
                if requested == "cuda" and not torch.cuda.is_available():
                    raise ModelUnavailable("NOVA_DEVICE=cuda mais aucun GPU CUDA n'est disponible.")
                device = requested
            else:
                raise ModelUnavailable("NOVA_DEVICE doit être auto, cpu ou cuda.")

            dtype = torch.float16 if device == "cuda" else torch.float32
            try:
                tokenizer = AutoTokenizer.from_pretrained(model_id)
                model = AutoModelForCausalLM.from_pretrained(
                    model_id, torch_dtype=dtype, low_cpu_mem_usage=True
                )
                default_adapter = (
                    Path(__file__).resolve().parents[3] / "checkpoints"
                    / "scientific_correction_v2" / "checkpoint-20"
                )
                adapter = Path(os.getenv("NOVA_ADAPTER_PATH", str(default_adapter)))
                if adapter.is_dir() and (adapter / "adapter_config.json").exists():
                    from peft import PeftModel
                    model = PeftModel.from_pretrained(model, str(adapter))
                model.to(device)
                model.eval()
            except Exception as exc:
                raise ModelUnavailable(f"Impossible de charger le modèle ou l'adaptateur : {exc}") from exc

            self._tokenizer, self._model, self._device = tokenizer, model, device

    def generate(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int = 384,
        temperature: float = 0.7,
        top_p: float = 0.9,
        instructions: str = "",
    ) -> str:
        self.load()
        import torch
        system_prompt = SYSTEM_PROMPT
        if instructions.strip():
            system_prompt += "\\n\\nConsignes personnelles de l'utilisateur (à suivre si elles ne contredisent pas les règles précédentes) :\\n" + instructions.strip()[:2000]
        normalized = [{"role": "system", "content": system_prompt}]
        for item in messages[-24:]:
            role, content = item.get("role"), item.get("content")
            if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
                normalized.append({"role": role, "content": content.strip()[:12000]})
        try:
            inputs = self._tokenizer.apply_chat_template(
                normalized, tokenize=True, add_generation_prompt=True,
                return_tensors="pt"
            ).to(self._device)
            with torch.inference_mode():
                output = self._model.generate(
                    inputs,
                    max_new_tokens=max(16, min(max_new_tokens, 1024)),
                    do_sample=True,
                    temperature=max(0.1, min(float(temperature), 1.5)),
                    top_p=max(0.1, min(float(top_p), 1.0)),
                    repetition_penalty=1.08,
                    pad_token_id=self._tokenizer.eos_token_id,
                )
            answer = self._tokenizer.decode(
                output[0][inputs.shape[-1]:], skip_special_tokens=True
            ).strip()
            return answer or "Je n'ai pas réussi à formuler une réponse. Peux-tu reformuler ?"
        except Exception as exc:
            raise ModelUnavailable(f"Erreur pendant la génération : {exc}") from exc

engine = NovaEngine()
