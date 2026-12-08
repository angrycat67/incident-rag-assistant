import { AlertTriangle, ArrowUpRight, BookOpenCheck } from 'lucide-react'
import type { Conflict } from '../api/client'

export function ConflictAlerts({ alerts, onSource }: { alerts: Conflict[]; onSource: (id:string) => void }) {
  // Show withdrawn guidance before other differences the model identified.
  const hasWithdrawnSource = (alert: Conflict) => alert.citations.some(c => c.lifecycle_status === 'deprecated')
  const ordered = [...alerts].sort((a, b) => Number(hasWithdrawnSource(b)) - Number(hasWithdrawnSource(a)))
  return <section className="panel" aria-labelledby="conflicts-title">
    <header className="panel-title"><div className={'title-icon '+(alerts.length ? 'amber' : '')}><BookOpenCheck size={18}/></div>
      <h2 id="conflicts-title">Conflicting guidance</h2><span className="count">{alerts.length}</span></header>
    {ordered.length ? <div className="alerts">{ordered.map(item => <div className="alert" key={item.doc_ids.join('/')}>
      <AlertTriangle className="alert-icon" size={17}/><div><strong>{item.classification === 'conditional' ? 'Conditional guidance' : 'Conflicting historical fixes'}</strong>
      <p>{item.description}</p><div className="conflict-sources">{item.citations.map(c => <div key={c.chunk_id}>
        <button className="source-chip" onClick={() => onSource(c.chunk_id)}>{c.doc_id}<ArrowUpRight size={12}/></button>
        <small>Updated {c.last_updated.slice(0,10)}</small>
        {c.is_stale_runbook && <span className="badge warn">Stale runbook</span>}
        {c.lifecycle_status === 'deprecated' && <span className="badge warn">Deprecated</span>}
        <span className="conflict-source-title">{c.title}</span>
      </div>)}</div></div></div>)}</div> :
      <p className="panel-message">No conflicting fixes were found in the retrieved evidence.</p>}
  </section>
}
