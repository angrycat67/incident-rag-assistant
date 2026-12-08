export type Mode = 'demo' | 'live'
export type Service = { service: string; team: string; tier: string; depends_on: string[] }
export type SymptomInput = { service: string; symptoms: string; logs: string }
export type TimelineEvent = { delta_t_sec: number; service: string; signature: string }
export type AlignedEvent = { current: TimelineEvent | null; historical: TimelineEvent | null; matched: boolean }
export type Citation = {
  chunk_id: string; doc_id: string; title: string; excerpt: string; env: string;
  lifecycle_status: string; last_updated: string; is_stale_runbook: boolean;
}
export type Source = { chunk_id: string; doc_id: string; title: string; doc_type: string; parent_text: string; service: string; last_updated: string; env: string }
export type ComparableCase = {
  doc_id: string; title: string; doc_type: string; service: string; chunk_id: string;
  evidence_excerpt: string; env: string; final_score: number; recency_days: number;
  last_updated: string; is_stale_runbook: boolean; is_cross_env_fallback: boolean;
  root_cause_class: string | null; fix_applied: string | null;
  timeline_alignment_pct: number; aligned_sequence: AlignedEvent[];
}
export type Decision = 'confirmed' | 'ruled_out'
export type Hypothesis = {
  node_id: string; parent_id: string | null; rank: number; status: 'pending' | Decision;
  confidence: number; hypothesis: string; service: string; citations: Citation[];
  read_only_check: { description: string; command: string; expected_if_true: string; is_mutating: false };
  operator_notes: string | null; pasted_output: string | null;
}
export type RootHypothesis = Hypothesis & { sub_hypotheses: Hypothesis[] }
export type Conflict = { classification: 'conditional' | 'conflicting'; description: string; doc_ids: string[]; citations: Citation[] }
export type Workspace = {
  session_id: string; mode: Mode;
  incident_context: SymptomInput & { owning_team: string; service_tier: string; dependencies: string[]; env: string };
  comparable_cases: ComparableCase[]; conflict_alerts: Conflict[]; investigation_tree: RootHypothesis[];
  cross_env_fallback_warning: boolean; low_precedent_warning: boolean;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

async function request(path: string, data?: unknown) {
  let response: Response
  try {
    response = await fetch('/api' + path, data === undefined ? undefined : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
    })
  } catch {
    throw new Error('The incident API is unreachable. Start the backend and try again.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail :
      Array.isArray(detail) ? detail.map(item => item.msg).join('. ') :
      response.status >= 500 ? 'The incident API could not complete the request. Check the backend and retry.' :
      'The request failed. Please retry.'
    throw new ApiError(response.status, message)
  }
  return response
}
async function json<T>(path: string, data?: unknown): Promise<T> {
  return (await request(path, data)).json()
}
const sessionPath = (id: string) => '/sessions/' + encodeURIComponent(id)
export const api = {
  health: () => json<{status: string; mode: Mode}>('/health'),
  services: () => json<{services: Service[]}>('/services'),
  investigate: (input: SymptomInput) => json<Workspace>('/investigate', input),
  restore: (id: string) => json<Workspace>(sessionPath(id)),
  feedback: (session_id: string, node_id: string, decision: Decision, operator_notes: string, pasted_output: string) =>
    json<Workspace>('/feedback', { session_id, node_id, decision, operator_notes, pasted_output }),
  source: (id: string, chunk: string) => json<Source>(sessionPath(id) + '/sources/' + encodeURIComponent(chunk)),
  report: async (session_id: string, format: 'markdown' | 'json') =>
    (await request('/escalate', { session_id, format })).text(),
}

export const sample: SymptomInput = {
  service: 'checkout-api',
  symptoms: 'Checkout requests return HTTP 504 after session lookups slow down. Auth pool waiters are rising.',
  logs: '00:00 redis-session connection limit reached\n+02m15s auth-service connection pool exhausted\n+03m30s checkout-api HTTP 504',
}
