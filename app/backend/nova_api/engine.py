"""Lazy Qwen + optional PEFT inference engine."""

from __future__ import annotations

import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any

SYSTEM_PROMPT = """Tu es Nova, un assistant IA francophone développé par Imortal Corp.
Ton modèle de base est Qwen2.5-1.5B-Instruct.
Tu es un logiciel : tu n'es pas humain, tu n'as pas d'âge humain, d'enfance,
de vécu personnel ni d'années d'apprentissage humain.
Ne prétends jamais être un robot ayant un âge ou une expérience humaine.
N'invente jamais ton identité, ton créateur, ton modèle ou des faits personnels.
Si tu ignores une information, dis-le clairement.
Réponds en français, avec des explications claires, utiles et honnêtes.
"""

IDENTITY_ANSWER = (
    "Je suis Nova, un assistant IA francophone développé par Imortal Corp. "
    "Je suis basé sur le modèle Qwen2.5-1.5B-Instruct. "
    "Je peux vous aider à répondre à des questions, expliquer des concepts, "
    "résoudre des problèmes et écrire du code, notamment en Python. "
    "Je suis un logiciel : je n'ai pas d'âge ni d'expérience humaine."
)
CREATOR_ANSWER = "J'ai été développé par Imortal Corp."
MODEL_ANSWER = "Mon modèle de base est Qwen2.5-1.5B-Instruct."


def _normalize_question(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.lower())
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = re.sub(r"[^a-z0-9 ]+", " ", value)
    return " ".join(value.split())


def _identity_reply(messages: list[dict[str, str]]) -> str | None:
    last_user = next(
        (
            item.get("content", "")
            for item in reversed(messages)
            if item.get("role") == "user" and isinstance(item.get("content"), str)
        ),
        "",
    )
    question = _normalize_question(last_user)
    if not question or len(question) > 180:
        return None

    if re.search(
        r"\b(quel est|c est quoi|donne moi|quel)\s+(ton|votre)\s+modele\b|\bsur quel modele\b|\btu utilises quel modele\b",
        question,
    ):
        return MODEL_ANSWER
    if re.search(
        r"\b(qui t a cree|qui ta cree|qui t a developpe|qui ta developpe|qui est ton createur|qui t a fabrique|qui ta fabrique)\b",
        question,
    ):
        return CREATOR_ANSWER
    if re.fullmatch(
        r"(qui es tu|qui est tu|tu es qui|vous etes qui|qui etes vous|presente toi|presentez vous|parle moi de toi|parle moi de vous)",
        question,
    ):
        return IDENTITY_ANSWER
    if re.search(
        r"\b(quel age as tu|tu as quel age|quel age a tu|as tu un age|combien d annees d experience|tu as combien d annees)\b",
        question,
    ):
        return "Je suis une intelligence artificielle, pas une personne. Je n'ai donc pas d'âge ni d'années d'expérience humaine."
    return None


class ModelUnavailable(RuntimeError):
    pass


class NovaEngine:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None
        self._tokenizer: Any = None
        self._device: str | None = None

    def unload(self) -> None:
        """Release the active inference model so a newly trained adapter can load."""
        with self._lock:
            self._model = None
            self._tokenizer = None
            self._device = None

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
                raise ModelUnavailable(
                    "Dépendances IA absentes. Installe requirements.txt."
                ) from exc

            model_id = os.getenv("NOVA_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
            requested = os.getenv("NOVA_DEVICE", "auto").lower()
            if requested == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            elif requested in {"cpu", "cuda"}:
                if requested == "cuda" and not torch.cuda.is_available():
                    raise ModelUnavailable(
                        "NOVA_DEVICE=cuda mais aucun GPU CUDA n'est disponible."
                    )
                device = requested
            else:
                raise ModelUnavailable("NOVA_DEVICE doit être auto, cpu ou cuda.")

            dtype = torch.float16 if device == "cuda" else torch.float32
            try:
                tokenizer = AutoTokenizer.from_pretrained(model_id)
                model = AutoModelForCausalLM.from_pretrained(
                    model_id, torch_dtype=dtype, low_cpu_mem_usage=True
                )
                # Adapter selection order:
                # 1) Explicit NOVA_ADAPTER_PATH, 2) newest personal local adapter,
                # 3) bundled scientific-correction fallback.
                configured_adapter = os.getenv("NOVA_ADAPTER_PATH", "").strip()
                local_adapters = Path.home() / ".nova4" / "adapters"
                default_adapter = (
                    Path(__file__).resolve().parents[3]
                    / "checkpoints"
                    / "scientific_correction_v2"
                    / "checkpoint-20"
                )
                if configured_adapter:
                    adapter = Path(configured_adapter).expanduser()
                else:
                    candidates = (
                        [
                            item
                            for item in local_adapters.iterdir()
                            if item.is_dir()
                            and (item / "adapter_config.json").is_file()
                            and (item / "adapter_model.safetensors").is_file()
                        ]
                        if local_adapters.is_dir()
                        else []
                    )
                    adapter = (
                        max(candidates, key=lambda item: item.stat().st_mtime)
                        if candidates
                        else default_adapter
                    )
                if adapter.is_dir() and (adapter / "adapter_config.json").exists():
                    from peft import PeftModel

                    model = PeftModel.from_pretrained(model, str(adapter))
                model.to(device)
                model.eval()
            except Exception as exc:
                raise ModelUnavailable(
                    f"Impossible de charger le modèle ou l'adaptateur : {exc}"
                ) from exc

            self._tokenizer, self._model, self._device = tokenizer, model, device

    def generate(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int = 384,
        temperature: float = 0.7,
        top_p: float = 0.9,
        instructions: str = "",
    ) -> str:
        # Réponses déterministes pour les questions d'identité : pas de génération
        # aléatoire, pas de chargement du modèle et aucune possibilité d'inventer.
        identity_reply = _identity_reply(messages)
        if identity_reply is not None:
            return identity_reply

        self.load()
        import torch

        system_prompt = SYSTEM_PROMPT
        if instructions.strip():
            system_prompt += (
                "\n\nConsignes personnelles de l'utilisateur (à suivre si elles ne contredisent pas les règles précédentes) :\n"
                + instructions.strip()[:2000]
            )
        normalized = [{"role": "system", "content": system_prompt}]
        for item in messages[-24:]:
            role, content = item.get("role"), item.get("content")
            if (
                role in {"user", "assistant"}
                and isinstance(content, str)
                and content.strip()
            ):
                normalized.append({"role": role, "content": content.strip()[:12000]})
        try:
            inputs = self._tokenizer.apply_chat_template(
                normalized,
                tokenize=True,
                add_generation_prompt=True,
                return_tensors="pt",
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
                output[0][inputs.shape[-1] :], skip_special_tokens=True
            ).strip()
            return (
                answer
                or "Je n'ai pas réussi à formuler une réponse. Peux-tu reformuler ?"
            )
        except Exception as exc:
            raise ModelUnavailable(f"Erreur pendant la génération : {exc}") from exc


engine = NovaEngine()
