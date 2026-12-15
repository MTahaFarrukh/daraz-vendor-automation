class ApplicationError(Exception):
    code = "application_error"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ConfigurationError(ApplicationError):
    code = "configuration_error"
    status_code = 503


class SheetsReadError(ApplicationError):
    code = "sheets_read_error"
    status_code = 502


class SheetsSchemaError(ApplicationError):
    code = "sheets_schema_error"
    status_code = 422


class AuthenticationError(ApplicationError):
    code = "authentication_error"
    status_code = 401


class RateLimitError(ApplicationError):
    code = "rate_limit_error"
    status_code = 429


class NotFoundError(ApplicationError):
    code = "not_found"
    status_code = 404


class DarazApiError(ApplicationError):
    code = "daraz_api_error"
    status_code = 502

    def __init__(
        self,
        message: str,
        *,
        daraz_code: str | None = None,
        http_status: int | None = None,
        retryable: bool = False,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.daraz_code = daraz_code
        self.http_status = http_status
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class DarazTokenError(ApplicationError):
    code = "daraz_token_error"
    status_code = 401


class DarazOAuthError(ApplicationError):
    code = "daraz_oauth_error"
    status_code = 400

    def __init__(self, message: str, *, reason_code: str = "oauth_failed") -> None:
        super().__init__(message)
        self.reason_code = reason_code


class ConflictError(ApplicationError):
    code = "conflict"
    status_code = 409


class ValidationError(ApplicationError):
    code = "validation_error"
    status_code = 422
