"""Failures the CLI maps onto documented exit codes."""


class ToolError(Exception):
    """An expected failure with a stable exit code."""

    exit_code = 1


class ValidationFailure(ToolError):
    """The request is incomplete, ambiguous, or internally inconsistent."""

    exit_code = 2


class AuthenticationFailure(ToolError):
    """The registry session is missing, expired, or was refused."""

    exit_code = 3


class PermissionFailure(ToolError):
    """The account cannot perform the operation on the selected target."""

    exit_code = 4


class DifferenceFailure(ToolError):
    """Audit or a read-only plan found configuration differences."""

    exit_code = 5


class PartialFailure(ToolError):
    """Some independent operations succeeded and others did not."""

    exit_code = 6


class Cancelled(ToolError):
    """The user declined a confirmation prompt."""

    exit_code = 7


class UnsupportedOperation(ToolError):
    """The registry or provider cannot perform the requested operation."""

    exit_code = 8


class InterfaceChanged(ToolError):
    """The registry page does not match the publishing interface this tool knows."""

    exit_code = 1
