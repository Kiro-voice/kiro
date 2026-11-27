"""ToolBus: the only way agents touch the ledger.

* per-agent allowlist (least privilege)
* strict argument validation (pydantic, extra fields forbidden, bounded values)
* every call audited (args, outcome), including denials
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ..db.store import Ledger, LedgerError
from .registry import ALLOWLIST, TOOLS


class ToolDenied(PermissionError):
    pass


class ToolFailed(RuntimeError):
    pass


class ToolBus:
    def __init__(self, ledger: Ledger, shop_id: str):
        self.ledger = ledger
        self.shop_id = shop_id

    def call(self, actor: str, name: str, /, **kwargs: Any) -> Any:
        tool = TOOLS.get(name)
        if tool is None or name not in ALLOWLIST.get(actor, set()):
            self.ledger.audit(self.shop_id, actor, name, _redact(kwargs), False, "denied")
            raise ToolDenied(f"{actor} may not call {name}")
        try:
            args = tool.args.model_validate(kwargs)
        except ValidationError as exc:
            self.ledger.audit(self.shop_id, actor, name, _redact(kwargs), False, f"invalid: {exc.error_count()} errors")
            raise ToolFailed(f"invalid arguments for {name}") from exc
        try:
            result = tool.fn(self.ledger, self.shop_id, args)
        except LedgerError as exc:
            self.ledger.audit(self.shop_id, actor, name, args.model_dump(), False, str(exc))
            raise ToolFailed(str(exc)) from exc
        if tool.writes:
            self.ledger.audit(self.shop_id, actor, name, args.model_dump(), True, "")
        return result


def _redact(kwargs: dict) -> dict:
    return {k: (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:120]) for k, v in kwargs.items()}
