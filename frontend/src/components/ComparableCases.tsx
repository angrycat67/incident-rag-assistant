import { useState } from 'react'
import { ArrowUpRight, BookOpenText, ChevronDown, ChevronRight, FileClock, Files, FileText, ScrollText, Search, Terminal } from 'lucide-react'
import type { ComparableCase, TimelineEvent } from '../api/client'
import { Dialog } from './Dialog'

const typeIcons = { ticket: FileText, postmortem: FileClock, runbook: BookOpenText, log: Terminal }
const typeLabels: Record<string, string> = { ticket:'Incident ticket', postmortem:'Postmortem', runbook:'Runbook', log:'Log excerpt' }
function formatDate(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? value : new Intl.DateTimeFormat('en-GB', {day:'2-digit', month:'short', year:'numeric', timeZone:'UTC'}).format(date)
}
function when(sec: number) {
  return '+' + Math.floor(sec / 60).toString().padStart(2,'0') + ':' + (sec % 60).toString().padStart(2,'0')
}
function EventCell({ event }: {event: TimelineEvent | null}) {
  return <td>{event ? <><b className="mono">{when(event.delta_t_sec)}</b><span>{event.signature}</span><small>{event.service}</small></> : '—'}</td>
}
export function Empty({title, children}:{title:string; children:string}) {
  return <div className="empty"><Search size={23}/><div><h3>{title}</h3><p>{children}</p></div></div>
}
export function CaseFlags({item}: {item: ComparableCase}) {
  return <>{item.is_cross_env_fallback && <span className="badge warn">Cross-environment</span>}
    {item.is_stale_runbook && <span className="badge warn">Stale runbook</span>}</>
}

export function ComparableCases({ cases, onSource, active, busy }: {
  cases: ComparableCase[]; onSource: (chunk: string) => void; active: boolean; busy: boolean;
}) {
  const [opened, setOpened] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  const selected = cases.find(c => c.doc_id === opened)
  return <section id="evidence" className="panel" aria-labelledby="cases-title">
    <header className="panel-title"><div className="title-icon"><Files size={18}/></div><h2 id="cases-title">Comparable cases</h2>
      {active && <span className="count">{cases.length}</span>}</header>
    {cases.length ? <div className="case-list">{(all ? cases : cases.slice(0,3)).map((item, index) => {
      const Icon = typeIcons[item.doc_type as keyof typeof typeIcons] ?? ScrollText
      return <button type="button" key={item.doc_id} className="case-row" onClick={() => setOpened(item.doc_id)}>
        <span className={'doc-icon '+item.doc_type}><Icon size={18}/></span>
        <span className="case-main"><span className="case-meta"><span>{item.doc_id}</span><i/>{typeLabels[item.doc_type] ?? item.doc_type}</span>
          <strong>{item.title}</strong>
          <span className="case-bottom">{item.service}<span>·</span>{formatDate(item.last_updated)}<CaseFlags item={item}/></span>
        </span>
        <span className="case-score"><b>{item.final_score.toFixed(2)}</b><small>Relevance</small></span>
        <ChevronRight size={16} aria-hidden="true"/><span className="sr-only">Open case ranked {index+1}</span>
      </button>
    })}
    {cases.length > 3 && <button className="show-all" onClick={() => setAll(!all)}>{all ? 'Show top 3 cases' : 'Show all '+cases.length+' cases'}<ChevronDown size={15} className={all ? 'rotate' : undefined}/></button>}</div> :
    <Empty title={busy ? 'Retrieving historical cases…' : active ? 'No matching cases' : 'Compare previous incidents'}>
      {busy ? 'The evidence will appear here when retrieval completes.' : active ? 'Try a more specific symptom or include an error signature.' : 'Add symptoms and run an investigation to compare historical evidence.'}</Empty>}
    {selected && <Dialog title="Comparable case" onClose={() => setOpened(null)} wide>
      <div className="detail-meta"><span>{selected.doc_id}</span><span>{typeLabels[selected.doc_type]}</span><span>{selected.env}</span><CaseFlags item={selected}/></div>
      <h3 className="detail-title">{selected.title}</h3>
      <dl className="facts"><div><dt>Service</dt><dd>{selected.service}</dd></div><div><dt>Last updated</dt><dd>{formatDate(selected.last_updated)}</dd></div>
        <div><dt>Relevance score</dt><dd>{selected.final_score.toFixed(3)}</dd></div></dl>
      <h4>Evidence excerpt</h4><blockquote>{selected.evidence_excerpt}</blockquote>
      <button className="text-button" onClick={() => onSource(selected.chunk_id)}>Open source <ArrowUpRight size={14}/></button>
      {selected.root_cause_class && <p className="prior-finding"><b>Recorded cause</b>{selected.root_cause_class.replaceAll('_',' ')}</p>}
      {selected.fix_applied && <p className="prior-finding"><b>Historical action</b>{selected.fix_applied}</p>}
      <div className="timeline-head"><h4>Timeline comparison</h4><span>{selected.timeline_alignment_pct}% alignment</span></div>
      {selected.aligned_sequence.length ? <div className="table-scroll"><table className="timeline"><thead><tr><th>Current incident</th><th>Historical case</th><th>Match</th></tr></thead>
        <tbody>{selected.aligned_sequence.map((pair,i) => <tr key={i}><EventCell event={pair.current}/><EventCell event={pair.historical}/><td>{pair.matched ? 'Yes' : '—'}</td></tr>)}</tbody></table></div> :
        <p className="muted">No timeline events are available to compare.</p>}
    </Dialog>}
  </section>
}
