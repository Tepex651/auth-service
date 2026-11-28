# Auth Service

Auth Service is a FastAPI backend and a Vue web app for registration, email verification, sign-in, and password recovery. The API manages browser sessions with HttpOnly access and refresh cookies and supports time-based one-time passwords (TOTP) for multi-factor authentication.

## Run locally

Install Docker with Docker Compose and `make`. On first setup, run both commands from the repository root.

```sh
cp .env.example .env
make setup-local
```

Compose starts PostgreSQL, runs the Alembic migrations, and starts the backend, frontend, nginx, and Mailpit. The example environment contains settings for local development.

| Service | Local address |
| --- | --- |
| Web app | [http://auth.localhost](http://auth.localhost) |
| API base | `http://auth.localhost/api/v1` |
| Mailpit inbox | [http://localhost:8025](http://localhost:8025) |

Register in the web app, open the verification link in Mailpit, then sign in to view your profile. Mailpit also captures password reset emails.

Use `make ps` to check service status, `make logs` to follow the logs, and `make down` to stop the stack.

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

Sign-in takes an email and password. If MFA is required, sign-in or refresh returns a `challenge_token`. Submit it with the TOTP `code` to `/api/v1/auth/mfa/verify` to finish. Successful sign-in and refresh set the `access_token` and `refresh_token` cookies.

## Tests

Install `uv` for the backend commands and run them from the repository root. [uv documentation](https://docs.astral.sh/uv/)

```sh
(cd backend && uv sync --locked)
make unit-tests
make integration-tests
```

The integration target starts and removes its own PostgreSQL test container. See the [integration test guide](backend/tests/integration/api/README.md) for running a subset or supplying a separate test database.

Run the end-to-end suite against the running Compose stack and Mailpit.

```sh
BASE_URL=http://auth.localhost make e2e-tests
```
