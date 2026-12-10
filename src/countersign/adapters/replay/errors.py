"""Errors for calls or source data that do not match the recorded run."""


class ReplayMismatch(ValueError):
    """The recorded run cannot supply this result."""


def require_equal(field: str, expected: object, *recorded: object) -> None:
    if any(value != expected for value in recorded):
        raise ReplayMismatch(f"TASK-15 recordings disagree on {field}")
