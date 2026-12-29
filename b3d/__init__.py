"""B3D local creation tools."""
__version__ = '0.5.0'


class B3DError(Exception):
    def __init__(self, code, message, details=None, retryable=False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.retryable = retryable
