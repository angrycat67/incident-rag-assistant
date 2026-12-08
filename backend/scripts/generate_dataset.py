"""Build the deterministic, fictional operations corpus and its hand-labeled queries."""

import argparse
import json
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@dataclass(frozen=True)
class Case:
    service: str
    cause: str
    symptom: str
    evidence: str
    exclusion: str
    historical_fix: str
    logs: tuple[str, str, str]
    env: str = "sandbox"


CASES = {
    "redis50": Case(
        "redis-session", "redis-client-limit",
        "A login test loop opened fresh Redis clients on every request. Checkout began returning HTTP 504.",
        "The small sandbox was configured for 50 connections. At 50 of 50 clients the next login "
        "received max number of clients reached. The test runner owned the repeated connections.",
        "Session keys were warm. Clearing cached values would leave all 50 connections occupied. "
        "The cache-clearing review PM-2026-041 explains the risk of concurrent refills.",
        "Connection reuse reduced the number of simultaneous session clients.",
        ("00:00 redis-session connected_clients=50 maxclients=50 rejected_connections rising",
         "+01m auth-service session lookup waiting for Redis",
         "+02m checkout-api HTTP 504 waiting for auth"),
    ),
    "auth_oom": Case(
        "auth-service", "auth-container-memory",
        "After an auth rollout, the checkout order-writer probe timed out and the auth pod became unavailable.",
        "At steady traffic the auth process repeatedly grew from 110 MiB to its 256 MiB memory limit. "
        "Kubernetes recorded OOMKilled and the restart count increased. A fresh order write succeeded "
        "when tested directly against the database in the same minute.",
        "The out-of-memory terminations explain the restarts. Repeated growth suggests a leak; "
        "a heap profile is needed to identify retained objects.",
        "The auth team found retained request buffers in a heap profile and corrected their lifetime.",
        ("00:00 auth-service readiness probe missed during rollout",
         "+01m checkout-api order-writer probe timed out",
         "+02m auth-service pod restart count increased"),
    ),
    "db_down": Case(
        "postgres-orders", "orders-database-unavailable",
        "The checkout order-writer probe timed out. Engineers suspected the single sandbox orders database was unavailable.",
        "Fresh connections from checkout failed, including a direct probe against the orders database. "
        "Existing connections also stopped responding while the database process was down.",
        "In this past outage auth stayed ready. A successful direct order write during the timeout "
        "would rule out this database outage.",
        "The database owner restored the failed instance.",
        ("00:00 postgres-orders database probe unavailable",
         "+01m checkout-api order-writer probe timed out",
         "+02m postgres-orders new connection refused"),
    ),
    "db_slots": Case(
        "postgres-orders", "orders-connection-leak",
        "Checkout could not save new orders on a single sandbox database. An existing database connection could still read an order.",
        "All 20 connection slots were occupied. New connections failed with SQLSTATE 53300: too many connections. "
        "Traces showed checkout's error path returned without closing its connection. Idle sessions "
        "from those completed requests accumulated on the one server.",
        "An existing connection completed a read in 3 ms. There was no database failover in this single-server sandbox.",
        "Checkout returned its borrowed database connection when an order request finished.",
        ("00:00 postgres-orders idle sessions rising connections=20/20",
         "+01m postgres-orders existing connection read succeeded",
         "+02m checkout-api cannot save new orders SQLSTATE 53300 too many connections"),
    ),
    "prod_db": Case(
        "postgres-orders", "database-primary-failure",
        "Checkout cannot save new orders. The production orders cluster lost its primary server.",
        "The cluster had ten database servers. Existing and new connections failed during the primary election.",
        "The server logs showed a failover and spare connection capacity.",
        "A standby took over and the writer reconnected.",
        ("00:00 postgres-orders primary server stopped",
         "+01m postgres-orders standby election started",
         "+02m checkout-api cannot save new orders"),
        "prod",
    ),
    "redis": Case(
        "redis-session", "redis-client-limit",
        "Checkout requests returned HTTP 504 after session lookups began to stall.",
        "The single Redis node reported 64 connected clients against maxclients=64. "
        "rejected_connections grew while existing clients continued to serve reads.",
        "The host had free memory, keys remained warm, and replication was absent in sandbox.",
        "Connection reuse reduced the number of simultaneous session clients.",
        ("00:00 redis-session connection limit reached",
         "+02m15s auth-service connection pool exhausted",
         "+03m30s checkout-api HTTP 504"),
    ),
    "pool": Case(
        "auth-service", "auth-pool-exhaustion",
        "The identity pool reported AUTH_POOL_WAIT. Checkout timed out waiting for authentication.",
        "All 16 outbound handles were leased and the wait queue grew to 42. "
        "Several handles remained leased long after their request spans ended.",
        "Redis accepted probe connections throughout the window. Token validation latency stayed flat.",
        "A corrected client lifecycle returned handles when request spans finished.",
        ("00:00 auth-service AUTH_POOL_WAIT",
         "+02m15s auth-service connection pool exhausted",
         "+03m30s checkout-api HTTP 504"),
    ),
    "locks": Case(
        "postgres-orders", "order-lock-contention",
        "Order persistence paused with SQLSTATE 55P03 and checkout showed lock timeout.",
        "The lock snapshot identified a long-lived transaction blocking order-row updates. "
        "Waiters shared one relation and the wait_event_type was Lock.",
        "The database had idle sessions and healthy storage latency.",
        "The owning team shortened the transaction that held the order-row lock.",
        ("00:00 postgres-orders tuple lock acquired",
         "+02m15s postgres-orders SQLSTATE 55P03 lock timeout",
         "+03m30s checkout-api order persistence timeout"),
    ),
    "edge": Case(
        "gateway-api", "gateway-upstream-queue",
        "At the ingress, requests waited in the upstream dispatch queue before reaching checkout.",
        "The pending-request gauge crossed its high-water mark of 96. "
        "GW_QUEUE_FULL appeared before the first upstream span.",
        "Checkout handlers were quick once a request reached them.",
        "The gateway team bounded the fan-in during synthetic load generation.",
        ("00:00 gateway-api pending dispatch high-water mark",
         "+02m15s gateway-api GW_QUEUE_FULL",
         "+03m30s gateway-api HTTP 503"),
    ),
    "memory": Case(
        "redis-session", "redis-memory-pressure",
        "Session lookups failed after the sandbox cache container reported OOMKilled.",
        "Resident memory approached the 256 MiB cgroup ceiling before the OOM event. "
        "Container memory.events recorded an oom_kill increment.",
        "Client counts remained below maxclients and there was no rise in rejected connections.",
        "The sandbox data-retention policy was corrected after the review.",
        ("00:00 redis-session RSS at cgroup ceiling",
         "+02m15s redis-session OOMKilled",
         "+03m30s auth-service session lookup unavailable"),
    ),
    "clock": Case(
        "auth-service", "auth-clock-skew",
        "Fresh tokens were rejected with JWT_NBF, even though their signatures were valid.",
        "Issuer time led the sandbox verifier by 95 seconds. Each rejected token's "
        "not-before field fell in the future according to the verifier.",
        "Pool utilization stayed low and existing tokens continued to validate.",
        "The platform team restored time synchronization on the verifier host.",
        ("00:00 auth-service verifier clock offset",
         "+02m15s auth-service JWT_NBF token not yet valid",
         "+03m30s gateway-api HTTP 401"),
    ),
    "budget": Case(
        "checkout-api", "checkout-time-budget",
        "Checkout exceeded its 400 ms request deadline while individual dependency spans succeeded.",
        "BUDGET_EXHAUSTED occurred after the serialized spans consumed the parent time budget. "
        "The recorded remaining budget was zero before response serialization.",
        "The auth wait queue was empty and postgres lock samples showed no blockers.",
        "Checkout's request-budget allocation was revised during a later change.",
        ("00:00 checkout-api remaining budget low",
         "+02m15s checkout-api BUDGET_EXHAUSTED",
         "+03m30s checkout-api request deadline exceeded"),
    ),
    "region": Case(
        "checkout-api", "regional-failover",
        "Checkout requests returned HTTP 504 after session lookups began to stall.",
        "A regional routing epoch changed before the errors. Cross-region handoffs sent "
        "requests to an unavailable replica. Both regions showed spare connection capacity.",
        "Single-node sandbox pools have no regional handoff or replica promotion path.",
        "The production routing owners completed the regional failover.",
        ("00:00 redis-session connection limit reached",
         "+02m15s auth-service connection pool exhausted",
         "+03m30s checkout-api HTTP 504"),
        "prod",
    ),
    "payment": Case(
        "payment-worker", "payment-ack-lag",
        "Payment acknowledgements stalled with ACK_DEADLINE and a growing settlement queue.",
        "The production settlement consumer fell behind while acknowledgements from its "
        "remote batch window remained outstanding. Consumer lag rose before redelivery.",
        "There is no validated sandbox precedent for the production batch schedule.",
        "The settlement team realigned the remote batch window with the consumer lease.",
        ("00:00 payment-worker settlement consumer lag",
         "+02m15s payment-worker ACK_DEADLINE",
         "+03m30s payment-worker settlement redelivery"),
        "prod",
    ),
    "stampede": Case(
        "redis-session", "cache-stampede",
        "Following a cold-cache interval, concurrent session-key refills overwhelmed the backing store.",
        "keyspace_misses rose sharply as hundreds of callers refilled the same cold keys. "
        "Backend fan-out increased while the Redis client count remained below its limit.",
        "PM-2026-041 records that flushing warm keys amplified the stampede in rehearsal.",
        "The owners retained warm keys and coalesced concurrent session refills.",
        ("00:00 redis-session cold keyspace misses",
         "+02m15s redis-session concurrent refill fan-out",
         "+03m30s auth-service backing store saturated"),
    ),
}

# IDs are permanent: reports and benchmark labels reference the same source across rebuilds.
TICKETS = [
    ("INC-2026-101", "redis", "Session connections hit the sandbox ceiling"),
    ("INC-2026-102", "pool", "Auth waiters delayed checkout"),
    ("INC-2026-103", "locks", "Order writes queued behind a row lock"),
    ("INC-2026-104", "edge", "Dispatch queue backpressure at ingress"),
    ("INC-2026-105", "memory", "Session container exceeded its memory budget"),
    ("INC-2026-106", "clock", "Fresh tokens rejected during clock drift"),
    ("INC-2026-107", "budget", "Checkout exhausted its parent deadline"),
    ("INC-2026-108", "region", "Checkout timeouts during regional failover"),
    ("INC-2026-109", "payment", "Settlement receipts missed the broker deadline"),
    ("INC-2026-110", "stampede", "Cold session keys triggered parallel refills"),
    ("INC-2026-111", "redis", "Checkout stalled after session client rejections"),
    ("INC-2026-112", "pool", "Leased identity handles outlived request spans"),
    ("INC-2026-113", "locks", "Sandbox transaction held the orders relation"),
    ("INC-2026-114", "edge", "Synthetic traffic saturated gateway dispatch"),
    ("INC-2026-115", "memory", "Cache RSS rose ahead of OOMKilled"),
    ("INC-2026-116", "redis50", "Login test filled all 50 sandbox Redis connections"),
    ("INC-2026-117", "auth_oom", "Auth pod kept restarting after the rollout"),
    ("INC-2026-118", "db_down", "Checkout order-writer probe timed out during a database outage"),
    ("INC-2026-119", "db_slots", "Checkout cannot save new orders on the single sandbox server"),
    ("INC-2026-120", "prod_db", "Checkout cannot save new orders after losing the production primary"),
]
POSTMORTEMS = [
    ("PM-2026-032", "redis", "Why session connections ran out"),
    ("PM-2026-033", "pool", "Identity pool leases were never returned"),
    ("PM-2026-034", "locks", "Orders lock contention during persistence"),
    ("PM-2026-035", "edge", "Gateway dispatch saturation under load"),
    ("PM-2026-036", "memory", "Session memory limit reached under retention load"),
    ("PM-2026-037", "clock", "Token issuer and verifier disagreed on time"),
    ("PM-2026-038", "budget", "Request budgets across sequential checkout spans"),
    ("PM-2026-039", "region", "Regional handoff caused a checkout timeout cascade"),
    ("PM-2026-040", "payment", "Settlement batch delay and acknowledgement loss"),
    ("PM-2026-041", "stampede", "Cache flushing amplified the session refill stampede"),
]
RUNBOOKS = [
    ("RB-2026-010", "redis", "Inspect Redis client saturation"),
    ("RB-2026-011", "pool", "Trace identity pool leases"),
    ("RB-2026-012", "locks", "Compare order blockers and blocked transactions"),
    ("RB-2026-013", "edge", "Inspect gateway queue receipt times"),
    ("RB-2026-014", "memory", "Correlate cgroup memory events with cache failures"),
    ("RB-2026-015", "clock", "Compare token validity with verifier time"),
    ("RB-2026-016", "budget", "Read the checkout span budget"),
    ("RB-2026-017", "region", "Inspect production regional handoff history"),
    ("RB-2026-018", "payment", "Trace settlement consumer lag"),
    ("RB-2024-019", "stampede", "Legacy response to cold session keys"),
    ("RB-2026-020", "auth_oom", "Inspect auth pod restart history and its memory limit"),
    ("RB-2026-021", "db_slots", "Compare existing and new database connections"),
]
LOGS = [
    (f"LOG-2026-{i:03}", key, f"{CASES[key].service} incident trace — {title}")
    for i, (_, key, title) in enumerate(POSTMORTEMS, 51)
]

# Field notes distinguish recurrences of the same failure class.
FIELD_NOTES = {
    "INC-2026-101": "Batch 18 reached exactly 64 established session clients; the refusal counter rose by 31.",
    "INC-2026-102": "During replay A, 16 occupied auth handles accounted for every lease in the sandbox.",
    "INC-2026-103": "A blocked order update shared the order-row identifier held by an earlier cart transaction.",
    "INC-2026-104": "Ingress accepted the request at 10:14:07; its first upstream span began 1.8 seconds later.",
    "INC-2026-105": "The container ended with exit code 137 immediately after the memory ceiling event.",
    "INC-2026-106": "The verifier rejected a token issued 11 seconds earlier. Its signing key remained valid.",
    "INC-2026-107": "The final serialization span started 12 milliseconds after the parent deadline.",
    "INC-2026-108": "The region-b trace showed two handoffs for the same request ID during routing convergence.",
    "INC-2026-109": "The settlement lease expired on batch 77 before the first remote receipt arrived.",
    "INC-2026-110": "A single session-key hash accounted for 38 parallel backing-store reads in one sample.",
    "INC-2026-111": "A checkout trace waited for a fresh session connection; warm-session requests completed normally.",
    "INC-2026-112": "Nine identity handles still carried finished trace IDs in a snapshot taken 30 seconds later.",
    "INC-2026-113": "A 43-second transaction held the row lock; the eight waiting sandbox orders had distinct trace IDs.",
    "INC-2026-114": "Dispatch latency increased during the synthetic burst while the downstream handler stayed below 25 ms.",
    "INC-2026-115": "The final memory sample was 254 MiB; only 12 of 64 client slots were occupied.",
    "INC-2026-116": "The refusal counter rose as the test loop requested its 51st connection.",
    "INC-2026-117": "Two consecutive auth processes ended at 256 MiB; both last termination records said OOMKilled.",
    "INC-2026-118": "The operator could reproduce the failed write with a direct database connection.",
    "INC-2026-119": "The idle sessions still carried request IDs that checkout had already marked finished.",
    "INC-2026-120": "Production reported a change of primary; the sandbox topology has no standby.",
}


def topology():
    services = [
        ("gateway-api", ["checkout-api", "auth-service"], "team-edge", "tier-1"),
        ("checkout-api", ["auth-service", "redis-session", "postgres-orders"], "team-checkout", "tier-1"),
        ("auth-service", ["redis-session"], "team-identity", "tier-1"),
        ("redis-session", [], "team-core-data", "tier-2"),
        ("payment-worker", [], "team-payments", "tier-2"),
        ("postgres-orders", [], "team-core-data", "tier-1"),
    ]
    return {"nodes": [dict(service=s, depends_on=deps, team=t, tier=tier)
                      for s, deps, t, tier in services]}


def document(doc_id, kind, key, title, index):
    case = CASES[key]
    archived = doc_id == "RB-2024-019"
    updated = date(2024, 3, 18) if archived else date(2026, 12, 2) - timedelta(days=index % 16)
    logs = "\n".join(case.logs)
    services = sorted({line.split()[1] for line in case.logs} - {case.service})
    meta = {
        "doc_id": doc_id, "doc_type": kind, "title": title, "env": case.env,
        "service": case.service, "related_services": services,
        "created_at": (updated - timedelta(days=3)).isoformat(), "last_updated": updated.isoformat(),
        "lifecycle_status": "deprecated" if archived else "active",
        "supersedes_doc_id": "RB-2024-019" if doc_id == "PM-2026-041" else None,
        "root_cause_class": case.cause,
        "fix_applied": "Historical cache flush" if archived else case.historical_fix if kind in {"ticket", "postmortem"} else None,
        "action_polarity": "recommend" if archived else "avoid" if doc_id == "PM-2026-041" else None,
    }
    if kind == "log":
        body = f"{logs}\n\nObserver annotation: {case.evidence}"
    elif kind == "ticket":
        body = (f"# {title}\n\n## Operator report\n{case.symptom}\n\n## Investigation\n"
                f"{case.evidence} {FIELD_NOTES[doc_id]}\n\n{case.exclusion}\n\n## Captured sequence\n```text\n{logs}\n```")
    elif kind == "postmortem":
        conclusion = (" This finding supersedes RB-2024-019. The legacy FLUSHALL advice "
                      "invalidated warm keys and intensified the cache stampede. "
                      "Compare keyspace misses and refill concurrency before interpreting the symptoms."
                      if doc_id == "PM-2026-041" else "")
        body = (f"# {title}\n\n## Impact and cause\n{case.symptom} {case.evidence}\n\n"
                f"## Timeline\n```text\n{logs}\n```\n\n## Review findings\n"
                f"{case.exclusion} {case.historical_fix}{conclusion}")
        if doc_id == "PM-2026-041":
            body += ("\n\n## Applying this finding to a 50-connection login test\n"
                     "In the later sandbox login test, connected_clients=50 and maxclients=50. Redis rejected "
                     "new connections, auth waited for session lookups, and checkout returned HTTP 504. "
                     "The old suggestion to clear the cache would leave the 50 client slots occupied. "
                     "Clearing warm keys during the earlier rehearsal sent a burst of reads to the backing store.")
    elif archived:
        body = (f"# {title}\n\n## Withdrawn guidance\nThe 2024 rehearsal runbook advised FLUSHALL "
                "for a sudden rise in session keyspace misses and refill concurrency. "
                "This historical advice is deprecated. PM-2026-041 records the resulting cache stampede.\n\n"
                "## Original observation\nThe sandbox had warm session keys before the incident; "
                "multiple concurrent callers requested each missing key during recovery.")
    else:
        body = (f"# {title}\n\n## When to investigate\n{case.symptom}\n\n"
                f"## Evidence to compare\n{case.evidence}\n\n## Scope and alternatives\n{case.exclusion}")
    return f"---\n{json.dumps(meta, indent=2, ensure_ascii=False)}\n---\n\n{body}\n"


# Each query labels a characteristic source. Labels are independent of retrieval scores.
# Fallback and conflict questions have additional, explicit expectations.
QUESTIONS = [
    ("redis-session", "Redis has 64 clients and new connections are being rejected.", "redis", "INC-2026-101"),
    ("checkout-api", "Checkout returns HTTP 504 after Redis reports its single-node connection ceiling.", "redis", "PM-2026-032"),
    ("auth-service", "AUTH_POOL_WAIT rose despite normal token validation and successful Redis probes.", "pool", "PM-2026-033"),
    ("auth-service", "The lease gauge stays at sixteen after identity request spans finish.", "pool", "INC-2026-112"),
    ("postgres-orders", "Order updates wait for one relation lock and return SQLSTATE 55P03.", "locks", "PM-2026-034"),
    ("checkout-api", "Order persistence timed out behind a long-lived blocking transaction.", "locks", "INC-2026-103"),
    ("gateway-api", "GW_QUEUE_FULL occurs before any upstream span starts.", "edge", "PM-2026-035"),
    ("gateway-api", "At ingress the dispatch queue passed 96 pending requests.", "edge", "RB-2026-013"),
    ("redis-session", "A sandbox session cache was OOMKilled near a 256 MiB ceiling.", "memory", "PM-2026-036"),
    ("auth-service", "Session lookups failed after an upstream cgroup reported oom_kill.", "memory", "LOG-2026-055"),
    ("auth-service", "JWT_NBF rejects only fresh tokens and verifier time lags the issuer.", "clock", "PM-2026-037"),
    ("gateway-api", "Users see HTTP 401 on freshly issued credentials with future not-before fields.", "clock", "LOG-2026-056"),
    ("checkout-api", "BUDGET_EXHAUSTED happens before serialization on an otherwise healthy request.", "budget", "PM-2026-038"),
    ("checkout-api", "The serialized checkout spans consume all 400 milliseconds.", "budget", "RB-2026-016"),
    ("redis-session", "Cold session keys triggered a burst of concurrent refills and backing store load.", "stampede", "PM-2026-041"),
    ("redis-session", "The old cache-flush advice is disputed after keyspace misses and refill fan-out.", "stampede", "PM-2026-041"),
    ("payment-worker", "Settlement consumer lag precedes ACK_DEADLINE and payment redelivery.", "payment", "PM-2026-040"),
    ("payment-worker", "Receipts from the remote batch window never arrive before the broker deadline.", "payment", "INC-2026-109"),
    ("postgres-orders", "Look for a time-ordered capture of a tuple lock followed by 55P03.", "locks", "LOG-2026-053"),
    ("gateway-api", "Dispatch pending requests grow before ingress returns 503.", "edge", "LOG-2026-054"),
    ("checkout-api", "Session clients hit maxclients, then identity waiters rise, then checkout times out.", "redis", "LOG-2026-051"),
    ("redis-session", "Container RSS approached the memory ceiling while client connections stayed low.", "memory", "INC-2026-115"),
    ("auth-service", "Previously issued tokens work but recently minted ones are not yet valid.", "clock", "RB-2026-015"),
    ("checkout-api", "The checkout parent deadline expired after sequential downstream requests.", "budget", "LOG-2026-057"),
    ("auth-service", "Identity shows AUTH_POOL_WAIT with all handles leased; the session client limit could also explain the wait.", "pool", "PM-2026-033"),
]


def golden_queries():
    queries = []
    for index, (service, text, key, doc_id) in enumerate(QUESTIONS, start=1):
        # Alternate verbatim observed logs and partial observations (the full trace is seldom available).
        observed = CASES[key].logs if index % 2 else CASES[key].logs[1:2]
        query = {
            "id": f"Q{index:02}", "service": service, "symptoms": text,
            "logs": "\n".join(observed), "relevant_doc_ids": [doc_id],
            "expected_fallback": CASES[key].env == "prod",
            "expected_conflict_docs": ["RB-2024-019", "PM-2026-041"] if key == "stampede" else [],
        }
        if index == 25:
            query["feedback"] = {
                "primary_cause": "auth-pool-exhaustion", "secondary_cause": "redis-client-limit",
                "output": "Auth handles returned normally during sampling. Redis refused new session clients at maxclients=64.",
            }
        queries.append(query)
    return queries


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def generate(destination):
    corpus = destination / "synthetic_corpus"
    corpus.mkdir(parents=True, exist_ok=True)
    write_json(destination / "service_map.json", topology())
    write_json(destination / "golden_eval.json", golden_queries())
    for kind, group in (("ticket", TICKETS), ("postmortem", POSTMORTEMS), ("runbook", RUNBOOKS), ("log", LOGS)):
        for index, (doc_id, key, title) in enumerate(group):
            extension = "log" if kind == "log" else "md"
            path = corpus / f"{doc_id}.{extension}"
            path.write_text(document(doc_id, kind, key, title, index), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DATA_DIR)
    destination = parser.parse_args().out
    generate(destination)
    print(f"Wrote {len(TICKETS) + len(POSTMORTEMS) + len(RUNBOOKS) + len(LOGS)} synthetic documents, "
          f"{len(topology()['nodes'])} services and {len(QUESTIONS)} labeled queries to {destination}")
