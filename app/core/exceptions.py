"""
Custom application exceptions.
Maps to HTTP status codes in the API layer.
"""


class AppError(Exception):
    """Base application error."""
    status_code: int = 500

    def __init__(self, message: str, detail: str | None = None):
        self.message = message
        self.detail = detail
        super().__init__(message)


class NotFoundError(AppError):
    status_code = 404

    def __init__(self, resource: str, resource_id: str):
        super().__init__(f"{resource} not found: {resource_id}")


class DuplicateError(AppError):
    status_code = 409

    def __init__(self, message: str):
        super().__init__(message)


class ValidationError(AppError):
    status_code = 422

    def __init__(self, message: str):
        super().__init__(message)


class IngestionError(AppError):
    status_code = 500

    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message, detail)


class GenerationError(AppError):
    status_code = 500

    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message, detail)


class ProviderError(AppError):
    status_code = 502

    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message, detail)


class JobNotReadyError(AppError):
    status_code = 409

    def __init__(self, job_id: str, status: str):
        super().__init__(f"Job {job_id} is not complete (status: {status})")
