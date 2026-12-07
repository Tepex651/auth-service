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
make integration-tests
```

The command starts PostgreSQL and Redis from `docker-compose.test.yml`, waits
for both services, and sets `TEST_DATABASE_URL` and `TEST_REDIS_PORT` (Redis on
`127.0.0.1:56379`). The API tests use Redis counters with a fresh signing key
per run to isolate their keys.
It stops the Compose project after the run, including on test failure.
The same command runs in CI.

## Application and database

`TEST_DATABASE_URL` identifies a maintenance PostgreSQL database, not the
application's test database. The role must have CREATE DATABASE permission;
the supplied database name must end in `_test`. Without the variable, tests
requiring PostgreSQL are skipped; connection or migration errors fail setup.

The session fixture creates a separate database named
`auth_api_<timestamp>_<random>_test`, applies Alembic migrations once, and
supplies that database's settings to the real application. The application
initializes its own engine and session factory. There are no SAVEPOINTs,
external test transactions, or overrides of `get_db_session`.

At the end of the run the application's pool is disposed and only the
newly created test database is dropped. Existing databases are not cleared.
Async API tests use `pytest.mark.asyncio(loop_scope="session")` to share the
application engine's event loop.

## Test accounts and cleanup

`user_payload_factory` generates usernames and emails containing a nanosecond
timestamp and random suffix. It tracks email addresses even if a request fails.
`account_factory` registers users through HTTP and, when requested, confirms
their email using the token captured from the outgoing message.

Each test has its own HTTP client, cookies, and recorded mailbox. After the
test, a cleanup fixture deletes the tracked users and their challenges,
refresh tokens, and MFA records. Created permissions are also tracked and
removed. Cleanup runs on test failures as well and does not use table counts
or compare database snapshots.

SQL is confined to fixture setup and teardown: allocating/deleting accounts,
arranging special states (administrator role, disabled/deleted accounts,
expired/revoked tokens), and seeding permissions. The API has no DELETE-user
endpoint or public API for all these states. Test bodies contain no database
sessions, SQL, ORM reads, or database assertions.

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

To run a subset of tests against a manually managed PostgreSQL container, run
these commands from the repository root:

```sh
docker compose -p auth-service-tests -f docker-compose.test.yml up -d --wait
(
  cd backend
  TEST_DATABASE_URL=postgresql://auth_test:auth_test@127.0.0.1:55432/auth_service_test \
    uv run pytest tests/integration/api -v
)
docker compose -p auth-service-tests -f docker-compose.test.yml down
```

The container uses tmpfs, so stopping it discards its database contents.
