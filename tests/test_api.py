from fastapi.testclient import TestClient

from app.main import app


def test_health():
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_index_serves_ui():
    client = TestClient(app)
    response = client.get("/")
    assert response.status_code == 200
    assert "JevArrOperator" in response.text
    assert "Assess activity queue" in response.text or "Operations" in response.text


def test_workflows_include_assess_queue():
    client = TestClient(app)
    response = client.get("/api/workflows")
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()]
    assert "assess_queue" in ids
