import { AlertTriangle, ArrowUpRight, BookOpenCheck } from 'lucide-react'
import type { Conflict } from '../api/client'

export function ConflictAlerts({ alerts, onSource }: { alerts: Conflict[]; onSource: (id:string) => void }) {
  return <section className="panel" aria-labelledby="conflicts-title">
    <header className="panel-title"><div className={'title-icon '+(alerts.length ? 'amber' : '')}><BookOpenCheck size={18}/></div>
      <h2 id="conflicts-title">Conflicting guidance</h2><span className="count">{alerts.length}</span></header>
    {alerts.length ? <div className="alerts">{alerts.map((item, i) => <div className="alert" key={i}>
      <AlertTriangle className="alert-icon" size={17}/><div><strong>{item.classification === 'conditional' ? 'Conditional guidance' : 'Conflicting historical fixes'}</strong>
      <p>{item.description}</p><div className="conflict-sources">{item.citations.map(c => <div key={c.chunk_id}>
        <button className="source-chip" onClick={() => onSource(c.chunk_id)}>{c.doc_id}<ArrowUpRight size={12}/></button>
        <small>Updated {c.last_updated.slice(0,10)}</small>
        {c.is_stale_runbook && <span className="badge warn">Stale runbook</span>}
        {c.lifecycle_status === 'deprecated' && <span className="badge warn">Deprecated</span>}
      </div>)}</div></div></div>)}</div> :
      <p className="panel-message">No conflicting fixes were found in the retrieved evidence.</p>}
  </section>
}
