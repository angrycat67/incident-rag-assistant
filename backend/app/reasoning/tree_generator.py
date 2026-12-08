from collections import defaultdict
import re
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, Field, create_model, field_validator

from app.ingestion.timeline_parser import parse_timeline
from app.reasoning.evidence import grounded_citations
from app.reasoning.llm_client import StructuredLLM
from app.schemas import (ChunkPayload, ComparableCase, ConflictAlert, IncidentContext,
                         InvestigationNode, ReadOnlyCheck, SubHypothesisNode)

# Each entry describes an observable signature that can discriminate a historical cause.
SIGNALS = {
    "auth-container-memory": ("The auth container may be restarting at its memory limit",
                              "Check the auth container's last termination reason, restart count and memory limit."),
    "orders-database-unavailable": ("The orders database may be unavailable to checkout",
                                    "A fresh direct database connection from checkout fails during the timeouts."),
    "orders-connection-leak": ("Checkout may be leaving database connections open",
                               "New connections fail while idle sessions from completed requests occupy the slots."),
    "redis-client-limit": ("Session connections may have reached the client limit",
                           "Rejected connections rise while the number of open clients stays at the configured ceiling."),
    "auth-pool-exhaustion": ("Authentication requests may be waiting for a pooled connection",
                             "Connection acquisition waits build before downstream requests time out."),
    "order-lock-contention": ("Order writes may be waiting on a database lock",
                              "Blocked writers or lock wait timeouts appear before the checkout deadline."),
    "gateway-upstream-queue": ("The gateway upstream queue may be saturated",
                               "Queue depth warnings appear before upstream requests begin timing out."),
    "redis-memory-pressure": ("The session store may be hitting its memory limit",
                              "Pod events show OOMKilled near the start of the reported failures."),
    "auth-clock-skew": ("Clock skew may be causing early token rejection",
                        "JWT_NBF failures coincide with a clock offset in the authentication logs."),
    "checkout-time-budget": ("Checkout may exhaust its deadline while dependencies are healthy",
                             "Request deadline errors occur without preceding dependency latency warnings."),
    "regional-failover": ("The symptoms resemble a historical regional routing failure",
                          "Routing or unreachable-upstream messages precede the timeout. Verify sandbox topology."),
    "payment-ack-lag": ("Payment acknowledgements may be delayed behind the consumer backlog",
                        "Consumer lag rises before ACK_DEADLINE messages appear."),
    "cache-stampede": ("Cold session keys may be triggering a burst of refill requests",
                       "A surge in cold-key misses precedes refill fan-out and request timeouts."),
}


class BranchDraft(BaseModel):
    hypothesis: str = Field(min_length=5, max_length=320)
    chunk_ids: list[str] = Field(min_length=1, max_length=3)
    observation: str = Field(min_length=3, max_length=360)
    diagnostic: Literal["logs", "events", "resources"]

    @field_validator("hypothesis", "observation")
    @classmethod
    def observation_only(cls, value: str) -> str:
        commands = r"(?:kubectl|redis-cli|flushall|flushdb|systemctl|sudo|drop\s+(?:table|database))"
        imperative = r"(?:^|[.!?]\s+|\b(?:should|must|please|try to)\s+)(?:restart|delete|patch|scale|apply|flush|purge)\b"
        if re.search(r"\b" + commands + r"\b|" + imperative, value, re.I):
            raise ValueError("Describe an observation. Diagnostic commands are supplied by the application.")
        return value


class RootDraft(BranchDraft):
    cause: str
    children: list[BranchDraft] = Field(min_length=1, max_length=2)


def node_id(cause: str, branch: str = "root") -> str:
    return uuid5(NAMESPACE_URL, "incident-assistant/" + cause + "/" + branch).hex[:20]


def check(service: str, diagnostic: str, observation: str) -> ReadOnlyCheck:
    choices = {
        "logs": (f"Read recent {service} logs", f"kubectl logs -n sandbox deployment/{service} --tail=100"),
        "events": (f"Inspect {service} pod events", f"kubectl describe pods -n sandbox -l app={service}"),
        "resources": (f"Inspect {service} resource use", f"kubectl top pods -n sandbox -l app={service}"),
    }
    description, command = choices[diagnostic]
    return ReadOnlyCheck(description=description, command=command, expected_if_true=observation)


def validate_citations(nodes: list[InvestigationNode], sources: dict[str, ChunkPayload]) -> list[InvestigationNode]:
    """Rebuild every citation from retrieved text, including every second-level node."""
    verified = []
    for node in nodes:
        node.citations = grounded_citations((x.chunk_id for x in node.citations), sources)
        if node.citations:
            children = []
            for child in node.sub_hypotheses:
                child.citations = grounded_citations((x.chunk_id for x in child.citations), sources)
                if child.citations:
                    children.append(child)
            node.sub_hypotheses = children
            verified.append(node)
    return verified


def draft_live_branches(selected: list[str], by_cause: dict[str, list[ComparableCase]],
                        sources: dict[str, ChunkPayload], context: IncidentContext,
                        history: list[SubHypothesisNode], conflicts: list[ConflictAlert],
                        llm: StructuredLLM) -> dict[str, RootDraft]:
    # Required, named branches prevent small local models from omitting a candidate,
    # inventing a cause label, or citing a different candidate's evidence.
    fields = {}
    evidence = {}
    for index, cause in enumerate(selected, 1):
        key = f"branch_{index}"
        chunks = [sources[r.chunk_id] for r in by_cause[cause][:2]]
        seen_ids = {c.chunk_id for c in chunks}
        for alert in conflicts:
            if not any(c.doc_id in alert.doc_ids for c in chunks):
                continue
            for citation in alert.citations:
                extra = sources[citation.chunk_id]
                if extra.chunk_id not in seen_ids and extra.root_cause_class == cause:
                    chunks.append(extra)
                    seen_ids.add(extra.chunk_id)
        chunks = chunks[:3]
        allowed_ids = Literal[tuple(c.chunk_id for c in chunks)]
        child_model = create_model(f"Check{index}", __base__=BranchDraft,
                                   chunk_ids=(list[allowed_ids], Field(min_length=1, max_length=2)))
        root_model = create_model(f"Hypothesis{index}", __base__=child_model,
                                  children=(list[child_model], Field(min_length=1, max_length=2)))
        fields[key] = (root_model, ...)
        evidence[key] = {"candidate_cause": cause, "sources": [
            {"chunk_id": c.chunk_id, "service": c.service, "env": c.env,
             "parent_text": c.parent_text[:1600]} for c in chunks]}
    schema = create_model("EvidenceTree", **fields)
    result = llm.ask(schema, "Each required branch refers to its corresponding candidate in the input. "
                     "Use tentative language for current causes. Historical measurements are comparison points. "
                     "Write each hypothesis and observation in at most 18 words. Use one discriminating child, "
                     "or two if the evidence calls for it. Copy a supporting chunk ID into each check. "
                     "Use feedback and output as positive or negative evidence, and distinguish conflicting histories.",
                     {"symptoms": context.symptoms, "logs": context.logs[:2400], "branches": evidence,
                      "history": [dict(cause=n.root_cause_class, hypothesis=n.hypothesis, decision=n.status,
                                       notes=(n.operator_notes or "")[:300], output=(n.pasted_output or "")[:450])
                                  for n in history[-8:]],
                      "conflicts": [a.model_dump(exclude={"citations"}) for a in conflicts[:5]]})
    return {cause: RootDraft(cause=cause, **getattr(result, f"branch_{i}").model_dump())
            for i, cause in enumerate(selected, 1)}


def generate_tree(context: IncidentContext, cases: list[ComparableCase], chunks: list[ChunkPayload],
                  conflicts: list[ConflictAlert], prior: list[InvestigationNode],
                  llm: StructuredLLM | None) -> list[InvestigationNode]:
    sources = {c.chunk_id: c for c in chunks}
    history = [n for root in prior for n in [root, *root.sub_hypotheses] if n.status != "pending"]
    rejected = {n.root_cause_class for n in prior if n.status == "ruled_out"}
    confirmed = {n.root_cause_class for n in prior if n.status == "confirmed"}
    by_cause: dict[str, list[ComparableCase]] = defaultdict(list)
    for case in cases:
        if case.root_cause_class and case.root_cause_class not in rejected and case.chunk_id in sources:
            by_cause[case.root_cause_class].append(case)
    selected = sorted(by_cause, key=lambda cause: cause not in confirmed)[:3]
    conflicting_ids = {i for alert in conflicts for i in alert.doc_ids}
    if llm and selected:
        drafts = draft_live_branches(selected, by_cause, sources, context, history, conflicts, llm)
    else:
        drafts = {}
        for cause in selected:
            rows = by_cause[cause]
            title, signal = SIGNALS.get(cause, (f"{cause.replace('-', ' ').capitalize()} may explain these symptoms",
                                                "The error signature repeats in the same order as in the cited source."))
            ids = [r.chunk_id for r in rows[:2]]
            observation = signal
            timeline = sources[rows[0].chunk_id].timeline_events
            if timeline:
                event = timeline[0]
                observation = f"Compare the first historical signal on {event.service} ({event.signature}) with the start of the incident."
            root_check = "events" if cause in {"redis-memory-pressure", "auth-container-memory"} else "logs"
            if any(r.doc_id in conflicting_ids for r in rows):
                child_title = "Which event occurred first in the conflicting histories?"
                observation = f"Compare the order of events in the conflicting histories. {signal}"
            elif cause in confirmed:
                child_title = "Does the same signature persist beyond the confirmed observation?"
            elif rejected:
                child_title = "Does this signature occur independently of the ruled-out cause?"
            else:
                child_title = "Does the historical event sequence match the current incident?"
            linked = next((a.citations for a in conflicts if any(r.doc_id in a.doc_ids for r in rows)), [])
            check_ids = list(dict.fromkeys([c.chunk_id for c in linked] + ids))[:3]
            child = BranchDraft(hypothesis=child_title, chunk_ids=check_ids, diagnostic="logs", observation=observation)
            children = [child]
            decisions = [n for n in history if n.root_cause_class == cause]
            if decisions:
                observations = parse_timeline(decisions[-1].pasted_output or "", rows[0].service)
                timing = "the operator's observation"
                if observations:
                    minutes, seconds = divmod(observations[0].delta_t_sec, 60)
                    timing = f"the observed event at +{minutes:02}:{seconds:02}"
                children.append(BranchDraft(hypothesis=f"Do pod events corroborate {timing}?",
                                            chunk_ids=ids, diagnostic="events",
                                            observation="Pod event timestamps overlap the interval in the operator's evidence."))
            drafts[cause] = RootDraft(hypothesis=title, observation=signal, cause=cause,
                                      diagnostic=root_check, chunk_ids=ids, children=children)

    nodes = []
    for cause in selected:
        branch = drafts.get(cause)
        if branch is None:
            continue
        best = by_cause[cause][0]
        allowed_sources = {k: s for k, s in sources.items() if s.root_cause_class == cause}
        common = dict(service=best.service, root_cause_class=cause, confidence=min(1, max(0, best.final_score)))
        root = InvestigationNode(**common, node_id=node_id(cause), rank=len(nodes) + 1,
                                 hypothesis=branch.hypothesis,
                                 citations=grounded_citations(branch.chunk_ids, allowed_sources),
                                 read_only_check=check(best.service, branch.diagnostic, branch.observation))
        for index, child in enumerate(branch.children, 1):
            root.sub_hypotheses.append(SubHypothesisNode(
                **common, node_id=node_id(cause, str(index)), parent_id=root.node_id, rank=index,
                hypothesis=child.hypothesis, citations=grounded_citations(child.chunk_ids, allowed_sources),
                read_only_check=check(best.service, child.diagnostic, child.observation)))
        nodes.append(root)
    return validate_citations(nodes, sources)


def retain_decisions(active: list[InvestigationNode], prior: list[InvestigationNode]) -> list[InvestigationNode]:
    """Preserve the exact check, source and notes to which an operator responded."""
    roots = {n.node_id: n for n in active}
    for previous in prior:
        decided_children = [n for n in previous.sub_hypotheses if n.status != "pending"]
        if previous.status == "pending" and not decided_children:
            continue
        fresh = roots.get(previous.node_id)
        if fresh is None:
            roots[previous.node_id] = previous.model_copy(update={"sub_hypotheses": decided_children})
            continue
        children = {n.node_id: n for n in fresh.sub_hypotheses}
        children.update({n.node_id: n for n in decided_children})
        base = fresh if previous.status == "pending" else previous
        roots[previous.node_id] = base.model_copy(update={"sub_hypotheses": list(children.values())})
    ordered = sorted(roots.values(), key=lambda n: n.status == "ruled_out")
    return [n.model_copy(update={"rank": i}) for i, n in enumerate(ordered, 1)]
