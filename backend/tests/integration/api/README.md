# API integration tests

Tests mirror the application's API modules:

| Application | Tests |
| --- | --- |
| `app/api/v1/routers/auth.py` | `tests/integration/api/v1/routers/test_auth.py` |
| `app/api/v1/routers/me.py` | `tests/integration/api/v1/routers/test_me.py` |
| `app/api/v1/routers/user.py` | `tests/integration/api/v1/routers/test_user.py` |
| `app/api/v1/routers/permission.py` | `tests/integration/api/v1/routers/test_permission.py` |

Run the full backend integration suite from the repository root:

```sh
make infra-up
make migrate
make integration-tests
```

Start the shared infrastructure once and leave it running between test runs.
The root `.env` supplies connection settings. The suite uses the migrated
local `DB_NAME` and a fresh signing key for Redis counters. It refuses
`ENV=prod` and requires a loopback PostgreSQL host.

Async API tests use `pytest.mark.asyncio(loop_scope="session")` to share the
application engine's event loop.

## Test accounts and cleanup

`user_payload_factory` generates usernames and emails containing a nanosecond
timestamp and random suffix.
`account_factory` creates users through `UserService` in the test session.
Registration and email confirmation scenarios use HTTP and extract tokens from
the recorded mailbox.

Each test has its own HTTP client, cookies, and recorded mailbox. Test sessions
commit to savepoints, and pytest rolls back the outer transaction at teardown.
Tests that request `concurrent_session_factory` use independent connections with real commits.
Their teardown removes only users created by the test and their related rows.

## Assertions

Scenarios make real HTTP requests through routers, auth dependencies,
services, repositories, and PostgreSQL. Only SMTP delivery is replaced;
message construction is real. Assertions check responses, cookies, captured
emails, and subsequent HTTP behavior: login with new/old credentials,
refresh-token reuse, access after role changes, and challenge reuse.

Coverage includes registration, email confirmation, login, password reset,
MFA, refresh/logout, the current user's profile/password, administrative
access, and permissions. Security expectations remain failing tests when the
application violates them. Permissions tests do not register a missing
production router themselves.

All router tests, including `test_me.py`, use the shared `api_client` and real
test database. There are no router-local FastAPI apps or mocked auth services.
The `/me` suite covers invalid sessions, current account state, password
changes, refresh-session revocation, and cookie attributes. Cookie setting
tests create the application with development or production cookie settings.

## Manual runs

Once the infrastructure is running, run an individual test from the repository root:

```sh
(
  cd backend
  uv run --locked --env-file ../.env pytest \
    tests/integration/api/v1/routers/test_auth.py::test_registration_cannot_assign_privileges_from_request
)
```
