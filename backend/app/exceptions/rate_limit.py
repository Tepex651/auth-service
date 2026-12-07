from app.exceptions.base import DomainException


class RateLimitExceeded(DomainException):
    error_type = "rate_limit_exceeded"
    http_status = 429

    def __init__(self, retry_after: int) -> None:
        super().__init__("Too many attempts")
        self.retry_after = retry_after


class RateLimitUnavailable(DomainException):
    error_type = "rate_limit_unavailable"
    http_status = 503
