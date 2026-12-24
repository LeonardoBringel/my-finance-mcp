"""Id of the HTTP request being served, shared by its log lines."""

import re
import uuid
from contextvars import ContextVar

_VALID = re.compile(r"[A-Za-z0-9-]{1,64}")

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def resolve_request_id(header: str | None) -> str:
    """The client's id when it is well formed, otherwise a new UUID4."""
    if header is not None and _VALID.fullmatch(header):
        return header
    return str(uuid.uuid4())
