"""Measure the running investigation API against the labeled synthetic queries."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


class ApiError(RuntimeError):
    def __init__(self, path, status, detail):
        super().__init__(f"{path} returned HTTP {status}: {detail}")
        self.status = status


class Api:
    def __init__(self, url, timeout, checkpoint=None):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.checkpoint = checkpoint
        self.saved = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint and checkpoint.exists() else {}

    def request(self, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(self.url + path, data=body, headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            detail = exc.read(1200).decode("utf-8", errors="replace")
            raise ApiError(path, exc.code, detail) from exc

    def investigation(self, query, payload):
        session_id = self.saved.get(query["id"])
        if session_id:
            try:
                state = self.request(f"/sessions/{quote(session_id, safe='')}")
            except ApiError as error:
                if error.status != 404:
                    raise
            else:
                if (all(state["incident_context"].get(k) == v for k, v in payload.items())
                        and all(n["status"] == "pending" for n in nodes(state))):
                    print(f"  {query['id']}: revalidating saved session", flush=True)
                    return state
        state = self.request("/investigate", payload)
        if self.checkpoint:
            self.saved[query["id"]] = state["session_id"]
            temporary = self.checkpoint.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.saved, indent=2), encoding="utf-8")
            temporary.replace(self.checkpoint)
        return state


def split_source(path):
    _, metadata, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return json.loads(metadata), body.strip()


def nodes(state):
    for root in state["investigation_tree"]:
        yield root
        yield from root["sub_hypotheses"]


def verify_citations(api, state, originals, expected_fallback, counts, issues):
    session_id = quote(state["session_id"], safe="")
    known = {}
    groups = [item["citations"] for item in nodes(state)]
    groups.extend(alert["citations"] for alert in state["conflict_alerts"])
    if not state["investigation_tree"] or any(not group for group in groups):
        issues.append("An investigation branch has no grounded evidence")
    for root in state["investigation_tree"]:
        if root["status"] == "pending" and not 1 <= len(root["sub_hypotheses"]) <= 2:
            issues.append(f"Pending hypothesis {root['node_id']} lacks the required diagnostic branches")
    if any(item["read_only_check"]["is_mutating"] is not False for item in nodes(state)):
        issues.append("An investigation step is marked as mutating")
    for group in groups:
        for citation in group:
            counts["citation_total"] += 1
            chunk_id, doc_id = citation["chunk_id"], citation["doc_id"]
            if chunk_id not in known:
                try:
                    known[chunk_id] = api.request(f"/sessions/{session_id}/sources/{quote(chunk_id, safe='')}")
                except RuntimeError as error:
                    issues.append(f"Unresolvable citation {chunk_id}: {error}")
                    known[chunk_id] = {}
            source = known[chunk_id]
            record = originals.get(doc_id)
            if not source or not record:
                issues.append(f"Missing source for {doc_id}/{chunk_id}")
                continue
            metadata, original_body = record
            excerpt = citation["excerpt"].strip()
            # An API source must be session-resolvable AND must match the original fixture.
            grounded = (source["chunk_id"] == chunk_id and source["doc_id"] == doc_id
                        and citation["title"] == metadata["title"] and excerpt
                        and excerpt in source["child_text"]
                        and " ".join(excerpt.split()) in " ".join(original_body.split()))
            if grounded:
                counts["citation_valid"] += 1
            else:
                issues.append(f"Citation does not match the retrieved corpus chunk: {chunk_id}")
            if metadata["env"] == "prod" and (not expected_fallback or not state["cross_env_fallback_warning"]):
                issues.append(f"Production source leaked into a sandbox-only branch: {chunk_id}")


def verify_feedback(api, query, state, originals, counts, issues):
    fixture = query["feedback"]
    counts["feedback_total"] += 1
    root = min(state["investigation_tree"], key=lambda item: item["rank"], default=None)
    if root is None or root["root_cause_class"] != fixture["primary_cause"]:
        observed = root["root_cause_class"] if root else "empty tree"
        issues.append(f"Feedback precondition: expected {fixture['primary_cause']} at rank 1, got {observed}")
        return
    update = api.request("/feedback", {
        "session_id": state["session_id"], "node_id": root["node_id"], "decision": "ruled_out",
        "operator_notes": "Comparison from synthetic evaluation", "pasted_output": fixture["output"],
    })
    verify_citations(api, update, originals, query["expected_fallback"], counts, issues)
    previous = next((item for item in nodes(update) if item["node_id"] == root["node_id"]), None)
    active = sorted((item for item in update["investigation_tree"] if item["status"] != "ruled_out"),
                    key=lambda item: item["rank"])
    if (previous and previous["status"] == "ruled_out" and previous["pasted_output"] == fixture["output"]
            and active and active[0]["rank"] == 1 and active[0]["root_cause_class"] == fixture["secondary_cause"]):
        counts["feedback_pass"] += 1
    else:
        observed = active[0]["root_cause_class"] if active else "empty tree"
        issues.append(f"Rule Out did not preserve evidence and promote {fixture['secondary_cause']} to rank 1 (got {observed})")


def evaluate(api, query, originals, counts):
    issues = []
    request = {field: query[field] for field in ("symptoms", "logs", "service")}
    state = api.investigation(query, request)
    cases = state["comparable_cases"]
    ordered_ids = [case["doc_id"] for case in cases[:5]]
    relevant = set(query["relevant_doc_ids"])
    if not relevant or relevant - originals.keys():
        raise ValueError(f"Invalid relevance labels in {query['id']}")
    recall = len(relevant.intersection(ordered_ids)) / len(relevant)
    first = next((rank for rank, doc in enumerate(ordered_ids, 1) if doc in relevant), None)
    fallback = query["expected_fallback"]
    if not fallback:
        counts["sandbox_count"] += 1
        counts["recall_sum"] += recall
        counts["rr_sum"] += 1 / first if first else 0
    if recall < 1:
        print(f"  {query['id']}: recall {recall:.2f}, expected {sorted(relevant)}, found {ordered_ids}")
    if state["cross_env_fallback_warning"] != fallback:
        issues.append(f"Expected fallback warning {fallback}, got {state['cross_env_fallback_warning']}")
    if fallback:
        counts["fallback_total"] += 1
        counts["fallback_pass"] += bool(state["cross_env_fallback_warning"] and any(
            row["env"] == "prod" and row["is_cross_env_fallback"] for row in cases))
    for case in cases:
        counts["case_total"] += 1
        source, _ = originals[case["doc_id"]]
        if case["env"] != source["env"]:
            issues.append(f"Wrong environment on {case['doc_id']}")
        if source["env"] == "prod" and not (case["is_cross_env_fallback"] and state["cross_env_fallback_warning"] and fallback):
            issues.append(f"Unflagged production case {case['doc_id']}")
            counts["env_leaks"] += 1
        if source["env"] == "sandbox" and case["is_cross_env_fallback"]:
            issues.append(f"Sandbox case flagged as cross-environment: {case['doc_id']}")
    if pair := set(query["expected_conflict_docs"]):
        counts["conflict_total"] += 1
        if any(alert["classification"] == "conflicting" and pair <= set(alert["doc_ids"])
               and pair <= {c["doc_id"] for c in alert["citations"]} for alert in state["conflict_alerts"]):
            counts["conflict_pass"] += 1
        else:
            issues.append(f"Missing cited conflict between {sorted(pair)}")
    verify_citations(api, state, originals, fallback, counts, issues)
    if query.get("feedback"):
        verify_feedback(api, query, state, originals, counts, issues)
    return issues


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8010/api", help="API base URL including /api")
    parser.add_argument("--data", type=Path, default=DATA_DIR)
    parser.add_argument("--require-mode", choices=["demo", "live"], help="Fail if the backend uses another mode")
    parser.add_argument("--timeout", type=int, default=600, help="Seconds allowed per API request")
    parser.add_argument("--checkpoint", type=Path, help="Save and reuse matching pending sessions on this API")
    args = parser.parse_args()
    api = Api(args.url, args.timeout, args.checkpoint)
    mode = api.request("/health")["mode"]
    if args.require_mode and mode != args.require_mode:
        raise ValueError(f"Requested {args.require_mode} benchmark but the API is in {mode} mode")
    queries = json.loads((args.data / "golden_eval.json").read_text(encoding="utf-8"))
    originals = {}
    for path in (args.data / "synthetic_corpus").iterdir():
        if path.suffix in {".md", ".log"}:
            meta, body = split_source(path)
            originals[meta["doc_id"]] = (meta, body)
    counts, failures = Counter(), []
    print(f"Evaluating {len(queries)} labeled queries in {mode} mode at {args.url}", flush=True)
    for index, query in enumerate(queries, start=1):
        started = monotonic()
        try:
            issues = evaluate(api, query, originals, counts)
        except (URLError, TimeoutError, OSError, ValueError, RuntimeError, KeyError) as error:
            raise RuntimeError(f"{query['id']} failed after {index - 1}/{len(queries)} completed queries: {error}") from error
        failures.extend(f"{query['id']}: {issue}" for issue in dict.fromkeys(issues))
        if mode == "live":
            print(f"  {index}/{len(queries)} {query['id']} completed in {monotonic()-started:.1f}s ({len(issues)} issues)", flush=True)
    sandbox = counts["sandbox_count"]
    if not all(counts[k] for k in ("case_total", "citation_total", "conflict_total", "feedback_total", "fallback_total", "sandbox_count")):
        raise ValueError("Benchmark lacks observations for one or more required metrics")
    recall = counts["recall_sum"] / sandbox
    print(f"Sandbox Recall@5: {recall:.3f} ({sandbox} queries, target >= 0.90)")
    print(f"Sandbox MRR@5: {counts['rr_sum'] / sandbox:.3f}")
    print(f"Unflagged environment leakage: {counts['env_leaks']}/{counts['case_total']} cases")
    print(f"Fallback warning activation: {counts['fallback_pass']}/{counts['fallback_total']}")
    print(f"Grounded citations: {counts['citation_valid']}/{counts['citation_total']}")
    print(f"Conflict recall: {counts['conflict_pass']}/{counts['conflict_total']}")
    print(f"Rule Out promotion: {counts['feedback_pass']}/{counts['feedback_total']}")
    gates = (recall >= .90, counts["env_leaks"] == 0, counts["fallback_pass"] == counts["fallback_total"],
             counts["citation_valid"] == counts["citation_total"], counts["conflict_pass"] == counts["conflict_total"],
             counts["feedback_pass"] == counts["feedback_total"])
    for failure in failures:
        print("  " + failure)
    return 0 if all(gates) and not failures else 1


if __name__ == "__main__":
    try:
        sys.exit(run())
    except (URLError, TimeoutError, OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"Benchmark could not finish: {error}", file=sys.stderr)
        sys.exit(2)
