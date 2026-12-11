import os
import re
import ssl
from asyncio import sleep
from pathlib import Path
from time import monotonic
from urllib.parse import SplitResult, urlsplit
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tests.browser_client import BrowserClient
from tests.database import delete_test_users, local_database_settings

from app.db.models.user import User
from app.settings import SMTP_Settings


@pytest.fixture
async def client():
    base_url = os.environ.get("E2E_BASE_URL") or os.environ.get("PUBLIC_BASE_URL") or "https://auth.localhost"
    endpoint = urlsplit(base_url)
    if endpoint.scheme not in {"http", "https"} or endpoint.hostname not in {
        "auth.localhost",
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        pytest.fail("E2E requires a local HTTP or HTTPS API", pytrace=False)

    certificate = Path(__file__).resolve().parents[3] / "nginx/.local-tls/auth.localhost.crt"
    verify = True
    if endpoint.scheme == "https" and endpoint.hostname == "auth.localhost" and certificate.is_file():
        verify = ssl.create_default_context(cafile=str(certificate))

    async with BrowserClient(base_url=base_url, timeout=15.0, trust_env=False, verify=verify) as client:
        yield client


@pytest.fixture
async def cleanup_sessions():
    engine = create_async_engine(local_database_settings().url_async)
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def email_client():
    smtp = SMTP_Settings.model_validate({})
    async with AsyncClient(
        base_url=os.getenv("BASE_MAIL_URL", f"http://{smtp.host}:{smtp.web_port}"), timeout=15.0, trust_env=False
    ) as client:
        yield client


async def mail_for_recipient(email_client, recipient: str):
    response = await email_client.get("/api/v1/search", params={"query": f'to:"{recipient}"'})
    response.raise_for_status()
    return [
        message
        for message in response.json()["messages"] or []
        if any(address["Address"] == recipient for address in message["To"])
    ]


@pytest.fixture
def mail_link(email_client):
    async def find_link(recipient: str, subject: str) -> SplitResult:
        deadline = monotonic() + 10
        while monotonic() < deadline:
            for message in await mail_for_recipient(email_client, recipient):
                if message["Subject"] != subject:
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
async def account(cleanup_sessions, client, email_client, mail_link):
    username = f"e2e-{uuid4().hex}"
    payload = {
        "username": username,
        "email": f"{username}@example.com",
        "password": "e2e-initial-password",
    }
    try:
        registered = await client.post("/api/v1/auth/register", json=payload)
        assert registered.status_code == 202, registered.text
        assert registered.json()["email"] == payload["email"]

        link = await mail_link(payload["email"], "Verify your email address")
        assert link.path == "/confirm-email"
        confirmed = await client.get("/api/v1/auth/confirm-email", params=link.query)
        assert confirmed.status_code == 201, confirmed.text
        yield payload
    finally:
        try:
            async with cleanup_sessions.begin() as session:
                user_id = await session.scalar(
                    select(User.id).where(User.email == payload["email"], User.username == username)
                )
                if user_id is not None:
                    await delete_test_users(session, [user_id])
        finally:
            ids = [message["ID"] for message in await mail_for_recipient(email_client, payload["email"])]
            if ids:
                deleted = await email_client.request("DELETE", "/api/v1/messages", json={"IDs": ids})
                deleted.raise_for_status()
