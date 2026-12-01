import os
import re
from asyncio import sleep
from time import monotonic
from urllib.parse import SplitResult, urlsplit
from uuid import uuid4

import pytest
from httpx import AsyncClient

from tests.browser_client import BrowserClient


@pytest.fixture
async def client():
    async with BrowserClient(base_url=os.getenv("BASE_URL", "http://localhost:8000"), timeout=15.0) as client:
        yield client


@pytest.fixture
async def email_client():
    async with AsyncClient(base_url=os.getenv("BASE_MAIL_URL", "http://localhost:8025"), timeout=15.0) as client:
        yield client


@pytest.fixture
def mail_link(email_client):
    async def find_link(recipient: str, subject: str) -> SplitResult:
        deadline = monotonic() + 10
        query = f'to:"{recipient}" subject:"{subject}"'
        while monotonic() < deadline:
            response = await email_client.get("/api/v1/search", params={"query": query})
            response.raise_for_status()
            messages = response.json()["messages"] or []
            for message in messages:
                if message["Subject"] != subject or not any(
                    address["Address"] == recipient for address in message["To"]
                ):
                    continue

                response = await email_client.get(f"/api/v1/message/{message['ID']}")
                response.raise_for_status()
                match = re.search(r"https?://\S+", response.json()["Text"])
                assert match, f"Mailpit message {message['ID']} has no link"
                return urlsplit(match.group())

            await sleep(0.2)
        pytest.fail(f"Mailpit did not receive {subject!r} for {recipient}")

    return find_link


@pytest.fixture
async def account(client, mail_link):
    username = f"e2e-{uuid4().hex}"
    payload = {
        "username": username,
        "email": f"{username}@example.com",
        "password": "e2e-initial-password",
    }
    registered = await client.post("/api/v1/auth/register", json=payload)
    assert registered.status_code == 202, registered.text
    assert registered.json()["email"] == payload["email"]

    link = await mail_link(payload["email"], "Verify your email address")
    assert link.path == "/confirm-email"
    confirmed = await client.get("/api/v1/auth/confirm-email", params=link.query)
    assert confirmed.status_code == 201, confirmed.text
    return payload
