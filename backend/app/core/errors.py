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
