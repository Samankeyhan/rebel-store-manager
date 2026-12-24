from typing import Literal

from pydantic import BaseModel, ConfigDict


class IntegrityStatusOut(BaseModel):
    """The integrity check made after the app started. Check keys only (tools/integrity_check: "a", "d1", ...)."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["pending", "ok", "failed", "incomplete"]
    problem_checks: list[str]
    unfinished_checks: list[str]
    checked_at: str | None
