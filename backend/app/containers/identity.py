from dataclasses import dataclass


@dataclass(frozen=True)
class ExternalPrincipal:
    subject_id: str
    email: str | None
    username: str | None
