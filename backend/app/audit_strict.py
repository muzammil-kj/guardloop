"""
Strict compliance mode helpers.

When an organization has strict_audit on, the change and its audit entry are
written by one database function, in one transaction. If the audit entry can't
be written, the database rolls the change back and this module returns an error.
"""
import logging

from fastapi import HTTPException

logger = logging.getLogger("guardloop.audit")


def is_strict(actor: dict) -> bool:
    return bool(actor.get("strict_audit"))


def actor_fields(actor: dict) -> tuple[str, str]:
    """The name and type to record in the audit log for this caller."""
    name = actor.get("actor_name") or "API key"
    kind = actor.get("actor_type") or "api_key"
    return str(name)[:200], kind


def run_strict(supabase, function: str, params: dict):
    try:
        result = supabase.rpc(function, params).execute()
    except Exception as exc:
        message = str(exc)
        logger.error("Strict audit call %s failed: %s", function, type(exc).__name__)
        if "not_found" in message:
            raise HTTPException(status_code=404, detail="Not found.")
        raise HTTPException(
            status_code=500,
            detail="Strict compliance mode: the audit record could not be written, "
                   "so the change was not applied.",
        )
    return result.data