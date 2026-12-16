# Auth service
Async authentication service with JWT-based access control, refresh token rotation, and multi-factor authentication.

## Features

- ✅ Registration & email verification  
- 🛡 JWT authentication (access & refresh tokens)  
- 🔄 Token lifecycle (rotation, revocation)  
- 🔑 MFA (TOTP / email)  
- 🔐 Password hashing (bcrypt)  
- ⚙️ Async FastAPI backend  
- 🐳 Docker support  
- 🧪 Tests (unit, integration, e2e)  

## Tech Stack

- **Backend:** Python3, FastAPI (async)
- **Database:** PostgreSQL(asyncpg), SQLAlchemy
- **Infrastructure:** Docker, Docker Compose
- **Security:** cryptography, bcrypt
- **Testing:** pytest (unit, integration, e2e)

## Installation

1. Clone repository
```sh
git clone https://github.com/Tepex651/auth-service.git
cd auth-service
cp .env.example .env
```

2. Install backend dependencies with [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
(cd backend && uv sync)
```

3. Run `make up` from the repository root. It applies migrations before starting
the app at `https://auth.localhost`. See the [local development guide](../README.md#run-locally)
for certificate setup.

## Tests

Run these commands from the repository root:

```sh
make unit-tests
make up
make integration-tests
make e2e-tests
```

Integration uses the migrated local `DB_NAME`. See the
[integration test README](tests/integration/api/README.md) for selective runs.

With the application running locally, run `make e2e-tests` against its API.
Each test registers its own account and removes its data at teardown.

## Architecture & Flows

### IAM domain boundaries

The project is moving toward this IAM architecture.

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 12, "rankSpacing": 18, "diagramPadding": 4}}}%%
flowchart TB
    API["API"]

    subgraph ORCH["Orchestration"]
        IAM["IAMService"]
    end

    subgraph DOMAIN["Domain services"]
        ID["`**IdentityService**
        UserService`"]
        AUTHN["`**AuthenticationService**
        TokenService · MFAService · ChallengeService`"]
        AUTHZ["`**AuthorizationService**
        RoleService · PermissionService`"]
    end

    subgraph INFRA["Infrastructure"]
        ID_REPO["Identity repositories<br/>Users · Providers · External identities"]
        AUTHN_REPO["Authentication repositories<br/>Tokens · MFA factors · Challenges"]
        AUTHZ_REPO["Authorization repositories<br/>Roles · Permissions · Role permissions"]
        CONNECTORS["Provider connectors<br/>LDAP · OIDC · SAML"]
        LIMITS["AuthRateLimiter"]
        EMAIL["EmailNotification"]
        PG[(PostgreSQL)]
        REDIS[(Redis)]
        SMTP["SMTP"]

        ID_REPO --> PG
        AUTHN_REPO --> PG
        AUTHZ_REPO --> PG
        LIMITS --> REDIS
        EMAIL --> SMTP
    end

    API -->|Sign-in, registration and recovery| IAM
    API -.->|Access check| AUTHZ
    IAM -->|Account operations and provider lookup| ID
    IAM -->|Credentials, challenges and sessions| AUTHN
    IAM ~~~ AUTHZ

    ID --> ID_REPO
    AUTHN --> AUTHN_REPO
    AUTHN --> CONNECTORS
    AUTHN --> LIMITS
    AUTHZ --> AUTHZ_REPO
    IAM -->|Send email| EMAIL
    AUTHZ ~~~ EMAIL
```

### Current flows

<details>
<summary>Sign-in flow</summary>

Both local and LDAP sign-in use `LoginRequest` with required `login` and `password` fields and an
optional `provider_id`.

| Sign-in method | Example request body |
| --- | --- |
| Local account | `{"login":"user@example.com","password":"<password>"}` |
| LDAP with `uid` | `{"provider_id":"local-openldap","login":"directory-user","password":"<password>"}` |
| LDAP with `mail` | `{"provider_id":"local-openldap","login":"user@example.com","password":"<password>"}` |

IAM validates and normalizes local `login` values as email addresses. For LDAP, the connector
uses the selected provider's `login_attribute` to look up the directory entry.
`GET /api/v1/auth/login-providers` lists enabled LDAP providers with their `id`, `name`, and
`login_attribute`.

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI
    participant IAM as IAMService
    participant ID as IdentityService
    participant AuthN as AuthenticationService
    participant Auth as AuthService

    Client->>API: POST /api/v1/auth/login (LoginRequest)
    Note over API: Validate LoginRequest and apply sign-in rate limits
    API->>IAM: sign_in(provider_id, credentials)
    IAM->>ID: resolve_login_source(provider_id)
    ID-->>IAM: Local or LDAP login source
    IAM->>AuthN: verify_credentials(source, credentials)
    Note over AuthN: Verify through UserService or LDAPConnector
    AuthN-->>IAM: Verified principal
    IAM->>ID: resolve_user(principal)
    Note over ID: Resolve or provision the local account
    ID-->>IAM: Local user
    IAM->>AuthN: continue_login(user)
    Note over AuthN: Require an active, confirmed account
    alt MFA required
        AuthN-->>IAM: Login challenge
        IAM-->>API: Login challenge
        API-->>Client: 200 with challenge_token
        Client->>API: POST /api/v1/auth/mfa/verify with challenge token and TOTP code
        API->>Auth: verify_mfa_challenge(code, challenge_token)
        Note over Auth: Validate the challenge and verify the TOTP code
        Auth->>AuthN: complete_login_after_mfa(challenge)
        AuthN-->>Auth: Session tokens
        Auth-->>API: Session tokens
        API-->>Client: 200 with HttpOnly session cookies
    else MFA disabled
        AuthN-->>IAM: Session tokens
        IAM-->>API: Session tokens
        API-->>Client: 200 with HttpOnly session cookies
    end
```

</details>

<details>
<summary>Registration and email verification</summary>

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI
    participant Auth as AuthService
    participant Users as UserService
    participant Challenges as ChallengeService
    participant Email as EmailNotification

    Client->>API: POST /api/v1/auth/register with username, email, and password
    API->>Auth: register(username, password, email)
    Auth->>Users: Create local user
    Auth->>Challenges: Start email verification challenge
    Challenges-->>Auth: Verification token
    Auth->>Email: Send verification link
    Auth-->>API: User registered
    API-->>Client: 202 Accepted

    Client->>API: GET /api/v1/auth/confirm-email?token=…
    API->>Auth: confirm_email(token)
    Auth->>Challenges: Validate email verification challenge
    Auth->>Users: Confirm email
    Auth->>Challenges: Consume verification challenge
    Auth-->>API: Email confirmed
    API-->>Client: 201 Created
```

</details>

## Authentication API

See the [project README](../README.md#browser-authentication) for endpoints,
cookie behavior, and the Origin and CSRF requirements.

## Configuration

```
DB_HOST=localhost
DB_PORT=5432
DB_USER=postgres
DB_PASSWORD=password
DB_NAME=iam
DB_CONN_POOL_SIZE=20
DB_CONN_MAX_OVERFLOW=10

# use it for test/local development only (openssl rand -hex 32)
SECRET_KEY=7e23e1a55eea04523ec90c86554b5640d2c1f6919e89efa9bb0a56efde5e7cf3

SMTP_TOKEN=0a5e54b0d9f685a652fcae6425af58af
SMTP_HOST=127.0.0.1
SMTP_PORT=1025
SMTP_WEB_PORT=8025

REDIS_HOST=localhost
REDIS_PORT=6379
# use it for test/local development only (openssl rand -base64 32)
ENCRYPTION_CURRENT_KEY=YADrK143ZO9TGwKAHKWr1QhRsUDqBj4_4_DtiH-QA-w=

LOG_LEVEL=DEBUG
BCRYPT_COST=4

APP_HOST=0.0.0.0
APP_PORT=8000
```

## License

MIT License © 2026
