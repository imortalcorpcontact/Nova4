"""Nova4 API shared by desktop, web and Android."""
import os
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .engine import ModelUnavailable, engine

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
