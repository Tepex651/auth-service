from fastapi.testclient import TestClient
import pytest


@pytest.fixture
def validation_client(app_factory):
    return TestClient(app_factory(request_validation={"required_headers": ["x-request-id"], "max_body_size": 10}))


def test_valid_request(validation_client):
    response = validation_client.post(
        "/post",
        headers={
            "x-request-id": "123",
            "content-type": "application/json",
        },
        json={"a": 1},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_required_header(validation_client):
    response = validation_client.post(
        "/post",
        headers={"content-type": "application/json"},
        json={"a": 1},
    )

    assert response.status_code == 400
    assert response.json() == {"error": "missing_required_header", "message": "Missing required header: x-request-id"}


def test_unsupported_content_type(validation_client):
    response = validation_client.post(
        "/post",
        headers={
            "x-request-id": "123",
            "content-type": "text/plain",
        },
        data="hello",
    )

    assert response.status_code == 415
    assert response.json() == {"error": "unsupported_media_type", "message": "Unsupported content type: text/plain"}


def test_large_request_body(validation_client):
    response = validation_client.post("/post", headers={"x-request-id": "123"}, json={"a": "long value"})

    assert response.status_code == 413
    assert response.json() == {"error": "content_too_large", "message": "Request body too large"}
