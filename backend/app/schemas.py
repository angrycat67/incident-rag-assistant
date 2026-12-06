"""HTTP and index contracts shared by both investigation modes."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Env = Literal["sandbox", "prod"]
DocType = Literal["ticket", "log", "postmortem", "runbook"]
Decision = Literal["confirmed", "ruled_out"]
Status = Literal["pending", "confirmed", "ruled_out"]


class TimelineEvent(BaseModel):
    delta_t_sec: int = Field(ge=0)
    service: str
    signature: str


class AlignedEvent(BaseModel):
    current: TimelineEvent | None = None
    historical: TimelineEvent | None = None
    matched: bool


class ChunkPayload(BaseModel):
    chunk_id: str
    parent_id: str
    doc_id: str
    doc_type: DocType
    title: str
    child_text: str
    parent_text: str
    env: Env
    service: str
    related_services: list[str] = Field(default_factory=list)
    created_at: str
    last_updated: str
    lifecycle_status: Literal["active", "deprecated"]
    supersedes_doc_id: str | None = None
    root_cause_class: str | None = None
    fix_applied: str | None = None
    action_polarity: str | None = None
    timeline_events: list[TimelineEvent] = Field(default_factory=list)


class ComparableCase(BaseModel):
    doc_id: str
    chunk_id: str
    title: str
    env: Env
    doc_type: DocType
    service: str
    evidence_excerpt: str
    final_score: float
    recency_days: int
    last_updated: str
    is_stale_runbook: bool
    is_cross_env_fallback: bool
    root_cause_class: str | None = None
    fix_applied: str | None = None
    timeline_alignment_pct: int = Field(ge=0, le=100)
    aligned_sequence: list[AlignedEvent]


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    excerpt: str
    env: Env
    last_updated: str
    lifecycle_status: Literal["active", "deprecated"]
    is_stale_runbook: bool


class ConflictAlert(BaseModel):
    classification: Literal["conditional", "conflicting"]
    description: str
    doc_ids: list[str]
    citations: list[Citation]


class ReadOnlyCheck(BaseModel):
    description: str
    command: str
    expected_if_true: str
    is_mutating: Literal[False] = False

    @field_validator("command")
    @classmethod
    def allow_catalog_commands(cls, command: str) -> str:
        # A closed grammar also rejects pipelines, substitution, flags and shell escapes.
        service = r"(?:gateway-api|checkout-api|auth-service|redis-session|payment-worker|postgres-orders)"
        patterns = (
            rf"kubectl logs -n sandbox deployment/{service} --tail=100",
            rf"kubectl describe pods -n sandbox -l app={service}",
            rf"kubectl top pods -n sandbox -l app={service}",
        )
        if not any(re.fullmatch(pattern, command) for pattern in patterns):
            raise ValueError("Choose an approved read-only sandbox diagnostic")
        return command


class SubHypothesisNode(BaseModel):
    node_id: str
    parent_id: str | None = None
    rank: int
    status: Status = "pending"
    confidence: float = Field(ge=0, le=1)
    hypothesis: str
    root_cause_class: str
    service: str
    citations: list[Citation]
    read_only_check: ReadOnlyCheck
    operator_notes: str | None = None
    pasted_output: str | None = None


class InvestigationNode(SubHypothesisNode):
    sub_hypotheses: list[SubHypothesisNode] = Field(default_factory=list)


class InvestigateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    service: str = Field(min_length=1, max_length=80)
    symptoms: str = Field(min_length=1, max_length=4000)
    logs: str = Field(default="", max_length=12000)


class IncidentContext(InvestigateRequest):
    env: Literal["sandbox"] = "sandbox"
    owning_team: str
    service_tier: str
    dependencies: list[str]


class WorkspaceState(BaseModel):
    session_id: str
    mode: Literal["demo", "live"]
    incident_context: IncidentContext
    comparable_cases: list[ComparableCase]
    conflict_alerts: list[ConflictAlert]
    investigation_tree: list[InvestigationNode]
    cross_env_fallback_warning: bool
    low_precedent_warning: bool


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str
    node_id: str
    decision: Decision
    operator_notes: str | None = Field(default=None, max_length=4000)
    pasted_output: str | None = Field(default=None, max_length=12000)


class EscalationRequest(BaseModel):
    session_id: str
    format: Literal["markdown", "json"] = "markdown"
