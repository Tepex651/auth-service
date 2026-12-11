from asyncio import sleep
from time import time
from urllib.parse import parse_qs

import pyotp
from httpx import AsyncClient, Response

AUTH = "/api/v1/auth"
ME = "/api/v1/users/me"


async def login(client: AsyncClient, account: dict[str, str]) -> Response:
    return await client.post(f"{AUTH}/login", json={"email": account["email"], "password": account["password"]})


def assert_session(response: Response) -> None:
    assert response.status_code == 200, response.text
    assert response.cookies.get("access_token")
    assert response.cookies.get("refresh_token")


async def next_totp_step(authenticator: pyotp.TOTP, previous_step: int) -> int:
    ready_at = (previous_step + 1) * authenticator.interval + 0.05
    while (now := time()) < ready_at:
        await sleep(ready_at - now)
    return int(now) // authenticator.interval


async def test_auth_flow(client, account):
    signed_in = await login(client, account)
    assert_session(signed_in)

    profile = await client.get(ME)
    assert profile.status_code == 200, profile.text
    user = profile.json()
    assert user["email"] == account["email"]
    assert user["username"] == account["username"]
    assert "password" not in user
    assert "hashed_password" not in user

    refreshed = await client.post(f"{AUTH}/refresh")
    assert_session(refreshed)
    assert refreshed.cookies["refresh_token"] != signed_in.cookies["refresh_token"]

    profile = await client.get(ME)
    assert profile.status_code == 200, profile.text
    assert profile.json()["id"] == user["id"]


async def test_refresh_restores_session_after_access_token_expires(client, account):
    signed_in = await login(client, account)
    assert_session(signed_in)
    assert (await client.get(ME)).status_code == 200

    cookie = next(cookie for cookie in signed_in.cookies.jar if cookie.name == "access_token")
    assert cookie.expires is not None
    assert cookie.value
    await sleep(max(0, cookie.expires - time()) + 1)

    # Resend the expired token to exercise the API's validation after the client drops it.
    client.cookies.delete("access_token")
    client.cookies.set("access_token", cookie.value)
    expired = await client.get(ME)
    assert expired.status_code == 401, expired.text
    client.cookies.delete("access_token")

    assert_session(await client.post(f"{AUTH}/refresh"))
    assert (await client.get(ME)).status_code == 200


async def test_logout(client, account):
    signed_in = await login(client, account)
    assert_session(signed_in)

    logged_out = await client.post(f"{AUTH}/logout")
    assert logged_out.status_code == 204, logged_out.text
    assert not client.cookies.get("access_token")
    assert not client.cookies.get("refresh_token")
    assert (await client.get(ME)).status_code == 401

    client.cookies.set("refresh_token", signed_in.cookies["refresh_token"])
    rejected = await client.post(f"{AUTH}/refresh")
    assert rejected.status_code == 401, rejected.text


async def test_mfa_enrollment_login_and_disable(client, account):
    assert_session(await login(client, account))

    setup = await client.post(f"{AUTH}/mfa/enable")
    assert setup.status_code == 200, setup.text
    enrollment = setup.json()
    authenticator = pyotp.parse_uri(enrollment["uri"])
    assert isinstance(authenticator, pyotp.TOTP)
    step = int(time()) // authenticator.interval
    verified = await client.post(
        f"{AUTH}/mfa/verify",
        json={"challenge_token": enrollment["challenge_token"], "code": authenticator.generate_otp(step)},
    )
    assert verified.status_code == 200, verified.text

    client.cookies.clear()
    challenge = await login(client, account)
    assert challenge.status_code == 200, challenge.text
    assert not challenge.headers.get_list("set-cookie")
    assert (await client.get(ME)).status_code == 401
    step = await next_totp_step(authenticator, step)
    signed_in = await client.post(
        f"{AUTH}/mfa/verify",
        json={"challenge_token": challenge.json()["challenge_token"], "code": authenticator.generate_otp(step)},
    )
    assert_session(signed_in)
    assert (await client.get(ME)).status_code == 200

    disable = await client.post(f"{AUTH}/mfa/disable")
    assert disable.status_code == 200, disable.text
    assert set(disable.json()) == {"challenge_token"}
    step = await next_totp_step(authenticator, step)
    disabled = await client.post(
        f"{AUTH}/mfa/verify",
        json={"challenge_token": disable.json()["challenge_token"], "code": authenticator.generate_otp(step)},
    )
    assert disabled.status_code == 200, disabled.text

    client.cookies.clear()
    assert_session(await login(client, account))


async def test_reset_password_via_email(client, account, mail_link):
    requested = await client.post(f"{AUTH}/reset-password", json={"email": account["email"]})
    assert requested.status_code == 200, requested.text

    link = await mail_link(account["email"], "Reset your password")
    assert link.path == "/reset-password/confirm"
    token = parse_qs(link.query)["token"][0]
    new_password = "e2e-reset-password"
    reset = await client.post(
        f"{AUTH}/reset-password/confirm",
        json={"token": token, "new_password": new_password, "confirm_password": new_password},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json() == {"message": "Password reset successfully. You can now sign in with your new password."}

    rejected = await login(client, account)
    assert rejected.status_code == 401, rejected.text
    assert_session(await login(client, dict(account, password=new_password)))
