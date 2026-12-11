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
origins = [
    x.strip() for x in os.getenv("NOVA_CORS_ORIGINS", "*").split(",") if x.strip()
]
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


# One GPU worker serializes inference and always takes the highest-priority waiting plan.
import itertools
import queue
import threading
from concurrent.futures import Future
from datetime import datetime, timezone
from fastapi import Request
from fastapi.responses import JSONResponse
from . import accounts

_inference_queue = queue.PriorityQueue()
_sequence = itertools.count()


def _inference_worker():
    while True:
        priority, sequence, future, args = _inference_queue.get()
        if future.set_running_or_notify_cancel():
            try:
                future.set_result(engine.generate(*args))
            except Exception as exc:
                future.set_exception(exc)
        _inference_queue.task_done()


threading.Thread(
    target=_inference_worker, daemon=True, name="nova-priority-inference"
).start()


def _bearer(authorization: str | None):
    return (
        authorization.removeprefix("Bearer ").strip()
        if authorization and authorization.startswith("Bearer ")
        else None
    )


@app.post("/api/accounts/register")
def account_register(payload: dict):
    try:
        result = accounts.register(
            str(payload.get("email", "")),
            str(payload.get("display_name", "")),
            str(payload.get("password", "")),
        )
        return result
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/accounts/login")
def account_login(payload: dict):
    try:
        return accounts.login(
            str(payload.get("email", "")), str(payload.get("password", ""))
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.get("/api/accounts/me")
def account_me(authorization: str | None = Header(default=None)):
    try:
        user = accounts.user_from_token(_bearer(authorization))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not user:
        raise HTTPException(
            status_code=401, detail="Connecte-toi pour accéder à ton compte."
        )
    return accounts.account_snapshot(user)


@app.get("/api/plans")
def plans():
    return {
        "plans": accounts.PLANS,
        "billing_enabled": bool(os.getenv("NOVA_STRIPE_SECRET_KEY")),
    }


@app.post("/api/billing/checkout")
def billing_checkout(payload: dict, authorization: str | None = Header(default=None)):
    user = accounts.user_from_token(_bearer(authorization))
    if not user:
        raise HTTPException(
            status_code=401, detail="Connecte-toi avant de choisir un forfait."
        )
    plan = str(payload.get("plan", ""))
    price_id = os.getenv(
        "NOVA_STRIPE_PRICE_PLUS"
        if plan == "plus"
        else "NOVA_STRIPE_PRICE_STUDIO" if plan == "studio" else ""
    )
    secret = os.getenv("NOVA_STRIPE_SECRET_KEY", "")
    if plan not in {"plus", "studio"}:
        raise HTTPException(status_code=400, detail="Forfait payant invalide.")
    if not secret or not price_id:
        raise HTTPException(
            status_code=503,
            detail="Paiement non configuré. Les identifiants Stripe et les prix doivent être ajoutés au serveur.",
        )
    try:
        import requests

        response = requests.post(
            "https://api.stripe.com/v1/checkout/sessions",
            auth=(secret, ""),
            data={
                "mode": "subscription",
                "line_items[0][price]": price_id,
                "line_items[0][quantity]": "1",
                "success_url": os.getenv(
                    "NOVA_PUBLIC_URL", "https://imortalcorpcontact.github.io/Nova4"
                )
                + "/compte.html?payment=success",
                "cancel_url": os.getenv(
                    "NOVA_PUBLIC_URL", "https://imortalcorpcontact.github.io/Nova4"
                )
                + "/offres.html?payment=cancelled",
                "client_reference_id": user["id"],
                "metadata[user_id]": user["id"],
                "metadata[plan]": plan,
                "subscription_data[metadata][user_id]": user["id"],
                "subscription_data[metadata][plan]": plan,
            },
            timeout=20,
        )
        response.raise_for_status()
        return {"checkout_url": response.json()["url"]}
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail="Impossible de créer la session de paiement."
        ) from exc


@app.post("/api/billing/webhook")
async def stripe_webhook(
    request: Request, stripe_signature: str | None = Header(default=None)
):
    secret = os.getenv("NOVA_STRIPE_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(status_code=503, detail="Webhook Stripe non configuré.")
    raw = await request.body()
    try:
        parts = dict(
            item.split("=", 1)
            for item in (stripe_signature or "").split(",")
            if "=" in item
        )
        timestamp = parts["t"]
        signed = timestamp.encode() + b"." + raw
        expected = (
            __import__("hmac")
            .new(secret.encode(), signed, __import__("hashlib").sha256)
            .hexdigest()
        )
        if abs(
            int(datetime.now(timezone.utc).timestamp()) - int(timestamp)
        ) > 300 or not __import__("hmac").compare_digest(expected, parts["v1"]):
            raise ValueError("signature")
        event = __import__("json").loads(raw)
        event_type = event.get("type")
        obj = event["data"]["object"]
        metadata = obj.get("metadata") or {}
        if (
            event_type == "checkout.session.completed"
            and obj.get("mode") == "subscription"
            and obj.get("payment_status") == "paid"
        ):
            plan, user_id = metadata.get("plan"), metadata.get("user_id")
            if plan in {"plus", "studio"} and user_id:
                accounts.set_plan(user_id, plan)
        elif event_type == "customer.subscription.deleted":
            user_id = metadata.get("user_id")
            if user_id:
                accounts.set_plan(user_id, "decouverte")
        return {"received": True}
    except Exception as exc:
        raise HTTPException(
            status_code=400, detail="Signature ou événement Stripe invalide."
        ) from exc


@app.post("/api/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, authorization: str | None = Header(default=None)):
    if training.snapshot()["status"] == "running":
        raise HTTPException(
            status_code=503,
            detail="Nova est en cours d'entraînement. Réessaie lorsque l'entraînement sera terminé.",
        )
    try:
        user = (
            accounts.user_from_token(_bearer(authorization)) if authorization else None
        )
        if authorization and not user:
            raise HTTPException(status_code=401, detail="Session invalide ou expirée.")
        priority = 2
        if user:
            allowed, used, limit = accounts.consume_quota(user)
            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail=f"Quota quotidien atteint ({used}/{limit}). Passe à un forfait supérieur pour augmenter ton quota.",
                )
            priority = accounts.PLANS.get(user["plan"], accounts.PLANS["decouverte"])[
                "priority"
            ]
        future = Future()
        _inference_queue.put(
            (
                priority,
                next(_sequence),
                future,
                (
                    [message.model_dump() for message in payload.messages],
                    payload.max_new_tokens,
                    payload.temperature,
                    payload.top_p,
                    payload.instructions,
                ),
            )
        )
        reply = future.result(timeout=900)
        return ChatResponse(reply=reply)
    except HTTPException:
        raise
    except TimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="La requête a expiré dans la file Nova."
        ) from exc
    except ModelUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/ready")
def ready():
    if not engine.loaded:
        raise HTTPException(
            status_code=503, detail="Le modèle n'est pas encore chargé."
        )
    return {"status": "ready"}


def _require_training_admin(authorization: str | None) -> None:
    expected = os.getenv("NOVA_TRAINING_TOKEN", "")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Entraînement désactivé : configure NOVA_TRAINING_TOKEN sur le serveur.",
        )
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
        raise HTTPException(
            status_code=400,
            detail="Paramètres hors limites (1–5 époques, LR 0.000001–0.001).",
        )
    raw = await dataset.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(
            status_code=413, detail="Fichier trop volumineux (maximum 20 Mo)."
        )
    temp = tempfile.NamedTemporaryFile(
        prefix="nova4-training-", suffix=".jsonl", delete=False
    )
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
        raise HTTPException(
            status_code=400,
            detail="Paramètres hors limites (1–5 époques, LR 0.000001–0.001).",
        )
    dataset_path = None
    try:
        dataset_path, count = training.create_wikipedia_dataset(
            topic, articles, language
        )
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
        raise HTTPException(
            status_code=502,
            detail=f"Impossible de récupérer les articles Wikipedia : {exc}",
        ) from exc
