"""Shared provider errors; cancellation must never be treated as a retryable failure."""


class ModelServiceError(RuntimeError):
    def __init__(self, message, *, code='provider_error', status_code=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


class ModelRequestCancelled(RuntimeError):
    pass
