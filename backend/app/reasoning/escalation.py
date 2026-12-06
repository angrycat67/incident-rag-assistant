import re

from app.schemas import TimelineEvent, WorkspaceState


def compile_report(state: WorkspaceState) -> dict:
    context = state.incident_context
    nodes = [node for root in state.investigation_tree for node in [root, *root.sub_hypotheses]]
    sources = {c.chunk_id: c for node in nodes for c in node.citations}
    sources.update({c.chunk_id: c for alert in state.conflict_alerts for c in alert.citations})
    return {
        "session_id": state.session_id, "mode": state.mode,
        "incident_context": context.model_dump(),
        "escalation_target": {"owning_team": context.owning_team, "service_tier": context.service_tier},
        "cross_env_fallback_warning": state.cross_env_fallback_warning,
        "low_precedent_warning": state.low_precedent_warning,
        "comparable_cases": [case.model_dump() for case in state.comparable_cases],
        "conflict_alerts": [alert.model_dump() for alert in state.conflict_alerts],
        **{status: [n.model_dump(exclude={"sub_hypotheses"}) for n in nodes if n.status == status]
           for status in ["confirmed", "ruled_out", "pending"]},
        "citations": [c.model_dump() for c in sources.values()],
    }


def block(value: str) -> str:
    fence = "`" * max(3, 1 + max((len(x) for x in re.findall(r"`+", value)), default=0))
    return f"\n{fence}text\n{value}\n{fence}\n"


def event_text(event: TimelineEvent | None) -> str:
    if event is None:
        return "—"
    minutes, seconds = divmod(event.delta_t_sec, 60)
    return f"+{minutes:02}:{seconds:02} {event.service} {event.signature}".replace("|", r"\|")


def render_markdown(state: WorkspaceState) -> str:
    report = compile_report(state)
    ctx = state.incident_context
    lines = [f"# Incident escalation · {ctx.service}", "",
             f"**Escalation target**  {ctx.owning_team} ({ctx.service_tier})", "",
             f"**Session**  {state.session_id}  ", f"**Environment**  sandbox  ", f"**Engine**  {state.mode}", "",
             "## Reported symptoms", block(ctx.symptoms)]
    if ctx.logs:
        lines.extend(["### Submitted logs", block(ctx.logs)])
    if state.low_precedent_warning:
        lines.append("> Low precedent. The retrieved evidence is weak. This incident may be novel.\n")
    if state.cross_env_fallback_warning:
        lines.append("> Cross-environment fallback. Production evidence may depend on a different topology.\n")
    for status, heading in [("confirmed", "Confirmed findings"), ("ruled_out", "Ruled-out checks"),
                            ("pending", "Open investigation steps")]:
        lines.extend(["", "## " + heading, ""])
        if not report[status]:
            lines.append("None recorded.")
        for node in report[status]:
            ids = ", ".join(c["chunk_id"] for c in node["citations"])
            lines.extend([f"### {node['hypothesis']}", f"**Sources**  {ids}",
                          block(node["read_only_check"]["command"]), node["read_only_check"]["expected_if_true"]])
            for field, label in [("operator_notes", "Operator notes"), ("pasted_output", "Operator-supplied output")]:
                if node[field]:
                    lines.extend([label, block(node[field])])
    lines.extend(["", "## Comparable cases", ""])
    if not state.comparable_cases:
        lines.append("No comparable cases met the retrieval threshold.")
    for case in state.comparable_cases:
        flags = [name for name, value in [("stale runbook", case.is_stale_runbook),
                                          ("cross-environment fallback", case.is_cross_env_fallback)] if value]
        lines.extend([f"### {case.doc_id} · {case.title}",
                      f"{case.env} · {case.service} · Updated {case.last_updated} ({case.recency_days} days old)",
                      f"Score {case.final_score:.3f} · Timeline alignment {case.timeline_alignment_pct}%",
                      f"**Source**  {case.chunk_id}"])
        if flags:
            lines.append(", ".join(flags))
        if case.aligned_sequence:
            lines.extend(["", "| Current incident | Historical case | Match |", "|---|---|---|"])
            for event in case.aligned_sequence:
                lines.append(f"| {event_text(event.current)} | {event_text(event.historical)} | "
                             f"{'yes' if event.matched else 'no'} |")
        lines.append("")
    lines.extend(["## Conflicting guidance", ""])
    if not state.conflict_alerts:
        lines.append("No conflicts detected in the retrieved sources.")
    for alert in state.conflict_alerts:
        lines.append(f"- {alert.classification.capitalize()} · {alert.description} ({', '.join(alert.doc_ids)})")
    lines.extend(["", "## Source citations", ""])
    for c in report["citations"]:
        flags = [c["env"], c["last_updated"], c["lifecycle_status"]]
        if c["is_stale_runbook"]:
            flags.append("stale runbook")
        lines.extend([f"- {c['chunk_id']} · {c['title']} ({', '.join(flags)})", block(c["excerpt"])])
    return "\n".join(lines) + "\n"
