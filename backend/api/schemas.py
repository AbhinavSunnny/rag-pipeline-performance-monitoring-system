"""Pydantic request/response schemas for the implemented Step 3 endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ReauthenticateRequest(BaseModel):
    approval_id: str = Field(min_length=1, max_length=200)
    step_up_assertion: str = Field(min_length=1)


class ReauthenticateResponse(BaseModel):
    step_up_id: str
    reauthenticated_at: datetime
    expires_at: datetime


class DecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    rationale: str = Field(min_length=1, max_length=4000)
    step_up_id: str = Field(min_length=1)


class DecisionResponse(BaseModel):
    approval_id: str
    state: str
    decision_id: str


class EvidenceValidationResponse(BaseModel):
    bundle_id: str
    completeness_state: str
    validated_at: datetime | None
    validated_by: str | None
