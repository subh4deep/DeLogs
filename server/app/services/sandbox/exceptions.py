"""Exceptions raised by the isolated sandbox execution subsystem."""


class SandboxError(Exception):
    """Base error for sandbox runner operations."""


class SandboxUnavailableError(SandboxError):
    """Raised when Docker or the configured sandbox runtime is unavailable."""


class UnsupportedRuntimeError(SandboxError):
    """Raised when a language/framework pair has no configured sandbox runner."""
