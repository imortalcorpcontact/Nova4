from fastapi.testclient import TestClient
from nova_api.main import app

client = TestClient(app)

def test_health_is_available_without_loading_model():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["service"] == "nova4-api"

def test_root_has_docs_link():
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["docs"] == "/docs"

def test_chat_rejects_empty_messages():
    response = client.post("/api/chat", json={"messages": []})
    assert response.status_code == 422


def test_chat_rejects_more_than_24_messages():
    messages = [{"role": "user", "content": "Salut"} for _ in range(25)]
    response = client.post("/api/chat", json={"messages": messages})
    assert response.status_code == 422

def test_chat_rejects_out_of_range_generation_settings():
    response = client.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "Salut"}], "temperature": 2.0},
    )
    assert response.status_code == 422

def test_chat_rejects_oversized_personal_instructions():
    response = client.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "Salut"}], "instructions": "x" * 2001},
    )
    assert response.status_code == 422


def test_training_status_is_public_but_does_not_expose_server_paths():
    response = client.get("/api/training/status")
    assert response.status_code == 200
    data = response.json()
    assert "cuda_available" in data
    assert "training_enabled" in data
    assert "output_dir" not in data


def test_training_start_requires_admin_token(monkeypatch):
    monkeypatch.delenv("NOVA_TRAINING_TOKEN", raising=False)
    response = client.post(
        "/api/training/start",
        files={"dataset": ("examples.jsonl", '{"messages":[{"role":"user","content":"Salut"},{"role":"assistant","content":"Bonjour"}]}\n', "application/jsonl")},
    )
    assert response.status_code == 503


def test_wikipedia_training_requires_admin_token(monkeypatch):
    monkeypatch.delenv("NOVA_TRAINING_TOKEN", raising=False)
    response = client.post(
        "/api/training/wikipedia",
        params={"topic": "astronomie", "articles": 5},
    )
    assert response.status_code == 503


def test_wikipedia_training_starts_with_server_generated_dataset(monkeypatch, tmp_path):
    from nova_api import training

    dataset = tmp_path / "wiki.jsonl"
    dataset.write_text('{"messages":[{"role":"user","content":"Sujet"},{"role":"assistant","content":"Réponse"}]}\n', encoding="utf-8")
    monkeypatch.setenv("NOVA_TRAINING_TOKEN", "test-secret")
    monkeypatch.setattr(training, "create_wikipedia_dataset", lambda topic, articles, language: (str(dataset), 7))
    monkeypatch.setattr(training, "start_training", lambda path, epochs, rate: None)
    response = client.post(
        "/api/training/wikipedia",
        params={"topic": "astronomie", "articles": 5, "language": "fr"},
        headers={"Authorization": "Bearer test-secret"},
    )
    assert response.status_code == 200
    assert response.json()["examples"] == 7
    assert response.json()["source"] == "Wikipedia"
