"""Nova4 API shared by desktop, web and Android."""
import os
import secrets
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .engine import ModelUnavailable, engine
from . import training

app = FastAPI(title="Nova4 API", version="0.1.0")
origins = [x.strip() for x in os.getenv("NOVA_CORS_ORIGINS", "*").split(",") if x.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)

class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)

class ChatRequest(BaseModel):
    messages: list[Message] = Field(min_length=1, max_length=24)
    max_new_tokens: int = Field(default=384, ge=16, le=1024)
    temperature: float = Field(default=0.7, ge=0.1, le=1.5)
    top_p: float = Field(default=0.9, ge=0.1, le=1.0)
    instructions: str = Field(default="", max_length=2000)

class ChatResponse(BaseModel):
    reply: str
    model: str = "Qwen2.5-1.5B-Instruct"
    provider: str = "Imortal Corp"

@app.get("/")
def root():
    return {"name": "Nova4 API", "docs": "/docs", "health": "/health"}

@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "nova4-api",
        "model_loaded": engine.loaded,
        "model_id": os.getenv("NOVA_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct"),
    }

@app.post("/api/chat", response_model=ChatResponse)
def chat(payload: ChatRequest):
    if training.snapshot()["status"] == "running":
        raise HTTPException(status_code=503, detail="Nova est en cours d'entraînement. Réessaie lorsque l'entraînement sera terminé.")
    try:
        reply = engine.generate(
            [message.model_dump() for message in payload.messages],
            payload.max_new_tokens,
            temperature=payload.temperature,
            top_p=payload.top_p,
            instructions=payload.instructions,
        )
        return ChatResponse(reply=reply)
    except ModelUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@app.get("/ready")
def ready():
    if not engine.loaded:
        raise HTTPException(status_code=503, detail="Le modèle n'est pas encore chargé.")
    return {"status": "ready"}


def _require_training_admin(authorization: str | None) -> None:
    expected = os.getenv("NOVA_TRAINING_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Entraînement désactivé : configure NOVA_TRAINING_TOKEN sur le serveur.")
    supplied = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Jeton administrateur invalide.")


@app.get("/api/training/status")
def training_status():
    try:
        import torch
        cuda_available = torch.cuda.is_available()
    except Exception:
        cuda_available = False
    state = training.snapshot()
    state.pop("output_dir", None)
    return {
        **state,
        "cuda_available": cuda_available,
        "training_enabled": bool(os.getenv("NOVA_TRAINING_TOKEN")),
    }


@app.post("/api/training/start")
async def start_training(
    dataset: UploadFile = File(...),
    epochs: int = 2,
    learning_rate: float = 0.00002,
    authorization: str | None = Header(default=None),
):
    _require_training_admin(authorization)
    if not dataset.filename or not dataset.filename.lower().endswith(".jsonl"):
        raise HTTPException(status_code=400, detail="Importe un fichier .jsonl.")
    if epochs < 1 or epochs > 5 or learning_rate < 0.000001 or learning_rate > 0.001:
        raise HTTPException(status_code=400, detail="Paramètres hors limites (1–5 époques, LR 0.000001–0.001).")
    raw = await dataset.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (maximum 20 Mo).")
    temp = tempfile.NamedTemporaryFile(prefix="nova4-training-", suffix=".jsonl", delete=False)
    try:
        temp.write(raw)
        temp.close()
        count = training.validate_jsonl(Path(temp.name))
        training.start_training(temp.name, epochs, learning_rate)
        return {"status": "started", "examples": count}
    except (ValueError, RuntimeError) as exc:
        Path(temp.name).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        Path(temp.name).unlink(missing_ok=True)
        raise


@app.post("/api/training/wikipedia")
def start_wikipedia_training(
    topic: str,
    articles: int = 10,
    language: Literal["fr", "en"] = "fr",
    epochs: int = 2,
    learning_rate: float = 0.00002,
    authorization: str | None = Header(default=None),
):
    _require_training_admin(authorization)
    if epochs < 1 or epochs > 5 or learning_rate < 0.000001 or learning_rate > 0.001:
        raise HTTPException(status_code=400, detail="Paramètres hors limites (1–5 époques, LR 0.000001–0.001).")
    dataset_path = None
    try:
        dataset_path, count = training.create_wikipedia_dataset(topic, articles, language)
        training.start_training(dataset_path, epochs, learning_rate)
        return {
            "status": "started",
            "examples": count,
            "source": "Wikipedia",
            "language": language,
            "topic": topic,
            "attribution": "Wikipedia, CC BY-SA 4.0 (selon les articles)",
        }
    except (ValueError, RuntimeError) as exc:
        if dataset_path:
            Path(dataset_path).unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        if dataset_path:
            Path(dataset_path).unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Impossible de récupérer les articles Wikipedia : {exc}") from exc
