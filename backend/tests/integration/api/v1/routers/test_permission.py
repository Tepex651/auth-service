"""HTTP scenarios for app.api.v1.routers.permission."""

import pytest

pytestmark = [pytest.mark.postgres, pytest.mark.asyncio(loop_scope="session")]


@pytest.mark.parametrize("state,status", [("anonymous", 401), ("user", 403), ("disabled", 403)])
async def test_permissions_require_current_admin(api_client, account_factory, access_token_factory, state, status):
    if state != "anonymous":
        account = await account_factory(role="user" if state == "user" else "admin", active=state != "disabled")
        api_client.cookies.set("access_token", access_token_factory(account, is_admin=state != "user"))
    response = await api_client.get("/api/v1/permissions")
    assert response.status_code == status, response.text


async def test_admin_lists_permissions_with_pagination(
    api_client, account_factory, access_token_factory, permission_factory
):
    admin = await account_factory(role="admin")
    api_client.cookies.set("access_token", access_token_factory(admin, is_admin=True))
    await permission_factory()
    response = await api_client.get("/api/v1/permissions", params={"limit": 1, "offset": 0, "sort_by": "action"})
    assert response.status_code == 200, response.text
    assert response.json()["count"] == 2
    assert len(response.json()["data"]) == 1
    assert response.json()["data"][0]["code"] == "users:read"
    assert response.json()["data"][0]["description"] == "Read users"

    next_page = await api_client.get("/api/v1/permissions", params={"limit": 1, "offset": 1, "sort_by": "action"})
    assert next_page.status_code == 200, next_page.text
    assert next_page.json()["data"][0]["code"] == "users:write"
    assert next_page.json()["data"][0]["description"] is None
