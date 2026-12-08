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
