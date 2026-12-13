"""Errors that carry the process exit code."""

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_NETWORK = 4


class WallError(Exception):
    code = 1

    def __init__(self, message):
        super().__init__(message)
        self.message = message


class UsageError(WallError):
    code = EXIT_USAGE


class NotFoundError(WallError):
    """Nothing there, or the input is not something wall supports."""

    code = EXIT_NOT_FOUND


class NetworkError(WallError):
    code = EXIT_NETWORK


class QuotaError(NetworkError):
    """The source says its download allowance is used up; the host is left alone until the quota resets."""
