# Auth Service

Auth Service is a FastAPI backend and a Vue web app for registration, email verification, sign-in, and password recovery. The API manages browser sessions with HttpOnly access and refresh cookies and supports time-based one-time passwords (TOTP) for multi-factor authentication.

## Run locally

Install Docker Engine 25 or later with Docker Compose, `make`, and OpenSSL. From the repository root:

```sh
cp .env.example .env
make up
```

`make up` waits for infrastructure, applies Alembic migrations, and waits for nginx to serve the API over HTTPS. The first run creates a self-signed certificate and key, `auth.localhost.crt` and `auth.localhost.key`, in `nginx/.local-tls/`. Trust the certificate locally to open the site without a browser warning. Run `make migrate` when you only need to update the schema.

After pulling changes, rebuild the application images before starting the updated stack:

```sh
make build
```

If `frontend/package-lock.json` changed, refresh the frontend's dependency volume before starting the updated stack:

```sh
docker compose stop frontend
docker compose run --rm --no-deps frontend npm ci
```

Then run `make up`. The one-off `npm ci` writes to the same dependency volume that Vite uses in Compose.

Compose and the host-side test and administration commands share the root `.env`. In an existing `.env`, set `PUBLIC_BASE_URL=https://auth.localhost` and add `https://auth.localhost` to `BROWSER_ORIGINS` before using the HTTPS endpoint.

| Service | Local address |
| --- | --- |
| Web app | [https://auth.localhost](https://auth.localhost) |
| API base | `https://auth.localhost/api/v1` |
| Mailpit inbox | [http://localhost:8025](http://localhost:8025) |

Register in the web app, open the verification link in Mailpit, then sign in to view your profile. Mailpit also captures password reset emails.

After migrations, install `uv` on the host and run this command from the repository root to create an administrator. The command prompts for an email and a password, then marks the account as confirmed. Use an address whose ownership you have verified.

```sh
make create-admin
```

The username comes from the part of the email before `@`. The command runs on the host and uses `DB_HOST` and `DB_PORT` from `.env`. Local Compose publishes PostgreSQL on `127.0.0.1`. If the host port is already in use, set `DB_PORT` in `.env` to a free port before starting Compose.

Use `make ps` to check service status, `make logs` to follow the logs, and `make down` to stop the stack. `make restart` restarts only running containers.

The backend exposes two internal probes. `GET /health/live` returns `200` when FastAPI responds.
`GET /health/ready` returns `200` after application startup and `503` outside the ready part of its
lifespan. Readiness tracks startup and shutdown without querying PostgreSQL, Redis, or SMTP.
Compose checks readiness at `127.0.0.1:8000` from inside the backend container. Nginx returns
`404` for public requests to `/health` and its subpaths.

### Private Prometheus metrics

Generate a random token with `openssl rand -hex 32` and set `METRICS_TOKEN` in the backend
environment. For local Compose, put it in the root `.env`, run `docker compose build backend`, then
run `make up`. An unset or blank token disables `GET /metrics`.

From the Compose network, target `backend:8000` with `metrics_path: /metrics`. Give Prometheus the
same token through `authorization.credentials_file`. It sends the token as `Authorization: Bearer …`.
An absent or invalid token returns `401`. Nginx returns `404` for `/metrics` and its subpaths on both
public listeners. The exporter exposes standard process metrics on Linux.

## Project layout

| Directory | Contents |
| --- | --- |
| [`backend/`](backend/) | Python 3.13, FastAPI, SQLAlchemy, Alembic migrations, and pytest suites |
| [`frontend/`](frontend/) | Vue 3, Vue Router, and Vite |
| [`nginx/`](nginx/) | Proxies the API and frontend on the same origin |

See the [backend notes](backend/README.md) for service internals and the [frontend notes](frontend/README.md) for Vue development commands.

## Authentication API

All paths below use the `/api/v1` prefix.

| Operation | Endpoint |
| --- | --- |
| Register and confirm email | `POST /auth/register`, `GET /auth/confirm-email` |
| Sign in, refresh, and sign out | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout` |
| Set up, verify, or disable TOTP | `POST /auth/mfa/enable`, `POST /auth/mfa/verify`, `POST /auth/mfa/disable` |
| Request and confirm a password reset | `POST /auth/reset-password`, `POST /auth/reset-password/confirm` |
| Read the current profile or change its password | `GET /users/me`, `POST /users/me/password` |

After sign-up, the web app asks the user to check their email. The link opens `/confirm-email`
in the web app, which calls `GET /api/v1/auth/confirm-email` with the one-time token. The API returns
`201` when it confirms the address. Vue Router opens sign-in and displays the outcome.

To confirm a password reset, send JSON with `token`, `new_password`, and `confirm_password` to
`POST /api/v1/auth/reset-password/confirm`. A successful reset returns `200` with a JSON
`message` and the user can sign in with the new password.

API errors include an `error` code and a human-readable `message`. Validation errors also
include `details` with messages and field names where applicable. Clients use the HTTP status
and error code to decide how to handle a failure.

Nginx serves `/confirm-email` and `/reset-password/confirm` with `Referrer-Policy: no-referrer`
so requests from these pages omit the `Referer` header.

### Browser authentication

The web app and `/api/v1` share an origin through nginx. Clients send credentials with their requests. The server uses host-only `access_token` and `refresh_token` cookies with `HttpOnly`, `SameSite=Lax`, `Path=/`, and a `Max-Age` matching each token's configured lifetime. In production (`ENV=prod`), cookies also use `Secure` and the browser needs HTTPS. The browser app keeps session tokens out of JavaScript.

| Scenario | API response and browser action |
| --- | --- |
| Sign-in or refresh succeeds | `200` with `{"message":"Authentication successful"}` and both session cookies. Sign-in accepts `email` and `password`. |
| Sign-in or refresh requires MFA | `200` with `{"challenge_token":"…"}`. Submit the token and the TOTP `code` to `POST /api/v1/auth/mfa/verify`. Completion sets both cookies and returns the success response. |
| The profile request has an expired or missing access token | `401` with `error: invalid_session`. The app calls `POST /api/v1/auth/refresh` once, completes MFA if required, and retries the profile request. |
| Refresh has a missing or unusable refresh token | `401` with `error: invalid_session`. Reusing a refresh token that was already rotated revokes its entire token family. The app redirects to sign-in. Disabled or unverified accounts are rejected with `403`. |
| Sign-out | `204`. The server revokes the refresh-token family identified by a valid or previously rotated refresh credential and always clears both session cookies. Sign-out leaves already issued access JWTs valid until their `exp` claim. The default lifetime is 30 seconds from issuance (`ACCESS_TTL=PT30S`). |

Vue Router checks the session before opening a route marked `requiresAuth`. If the session cannot
be restored or refresh requires MFA, the router opens sign-in and returns to the protected route
after authentication.

Before an API mutation request, fetch `GET /api/v1/auth/csrf` with credentials and send its `csrf_token` in the `X-CSRF-Token` header. The API compares the header with a host-only HttpOnly cookie and requires the request's `Origin` to be on the allowlist. A rejected origin returns `403` with `error: untrusted_origin`. A missing or invalid CSRF token returns `403` with `error: invalid_csrf_token`.

Set `BROWSER_ORIGINS` to a JSON array of exact origins, with scheme and port as applicable. The same allowlist controls credentialed CORS and API mutations. In production, configure the HTTPS origin explicitly. Cookie authentication also applies to clients outside the web app. [Local settings example](.env.example)

## Tests

Install `uv` for the backend commands and run them from the repository root. [uv documentation](https://docs.astral.sh/uv/)

```sh
(cd backend && uv sync --locked)
make unit-tests
make up
make integration-tests
make e2e-tests
```

The integration tests use the local `DB_NAME` and Redis. Run `make migrate` if the schema is new or has changed. Most tests roll back their transaction. Tests that exercise concurrent commits remove their own accounts afterward. See the [integration test guide](backend/tests/integration/api/README.md) for selective runs.

E2E uses `PUBLIC_BASE_URL` from `.env` and removes its accounts, related rows, and Mailpit messages at teardown. If your system resolver cannot find `auth.localhost`, add `127.0.0.1 auth.localhost` to the hosts file. CI starts the full stack with `make up` and runs integration and E2E in one job, with E2E going through nginx. Coverage still runs if E2E fails.
