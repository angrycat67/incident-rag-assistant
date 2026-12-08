import { useState } from 'react'
import { ArrowUpRight, Check, ChevronDown, GitBranch, ListTree, LoaderCircle, SquareTerminal, X } from 'lucide-react'
import type { Decision, Hypothesis, RootHypothesis } from '../api/client'
import { Empty } from './ComparableCases'

type Feedback = (id: string, decision: Decision, notes: string, output: string) => Promise<void>
const labels = { confirmed: 'Confirmed', ruled_out: 'Ruled out', pending: 'Pending' }
function CheckDetail({node, onSource, onFeedback, disabled, observation}: {
  node: Hypothesis; onSource: (id:string)=>void; onFeedback: Feedback; disabled: boolean; observation?: string;
}) {
  const [notes, setNotes] = useState(node.operator_notes ?? '')
  const [output, setOutput] = useState(node.pasted_output ?? '')
  const [submitting, setSubmitting] = useState<Decision | null>(null)
  const [error, setError] = useState('')
  async function decide(decision: Decision) {
    setSubmitting(decision); setError('')
    try { await onFeedback(node.node_id, decision, notes, output) }
    catch(e) { setError(e instanceof Error ? e.message : 'Could not submit feedback.') }
    finally { setSubmitting(null) }
  }
  return <div className="check-detail">
    <div className="citations">{node.citations.map(c => <button className="source-chip" type="button" key={c.chunk_id} onClick={() => onSource(c.chunk_id)}>{c.doc_id}<ArrowUpRight size={12}/></button>)}</div>
    <div className="check-box"><div className="check-header"><SquareTerminal size={14}/>Read-only check</div>
      <p>{node.read_only_check.description}</p><pre>{node.read_only_check.command}</pre>
      <div className="expected"><b>Expected if true</b><span>{node.read_only_check.expected_if_true}</span></div>
    </div>
    {node.status === 'pending' ? <>
      <label htmlFor={'output-'+node.node_id}>Diagnostic output <span>Optional</span></label>
      <textarea id={'output-'+node.node_id} rows={2} maxLength={12000} className="output" placeholder="Paste the output you observed" value={output}
        disabled={disabled} onChange={e => setOutput(e.target.value)}/>
      {observation && !output && <button type="button" className="text-button" disabled={disabled}
        onClick={() => setOutput('Simulated observation\n' + observation)}>Use simulated {node.service} observation</button>}
      <label htmlFor={'notes-'+node.node_id}>Operator notes <span>Optional</span></label>
      <input id={'notes-'+node.node_id} type="text" maxLength={4000} value={notes} placeholder="Record your conclusion" disabled={disabled} onChange={e => setNotes(e.target.value)}/>
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="actions"><button className="confirm" disabled={disabled} onClick={() => void decide('confirmed')}>
        {submitting === 'confirmed' ? <LoaderCircle size={14} className="spin"/> : <Check size={14}/>}Confirm</button>
        <button className="secondary" disabled={disabled} onClick={() => void decide('ruled_out')}>
          {submitting === 'ruled_out' ? <LoaderCircle size={14} className="spin"/> : <X size={14}/>}Rule out</button></div>
    </> : <div className="recorded">
      {node.operator_notes && <p><b>Operator notes</b>{node.operator_notes}</p>}
      {node.pasted_output && <div><b>Recorded output</b><pre>{node.pasted_output}</pre></div>}
    </div>}
  </div>
}

export function InvestigationTree({ nodes, onSource, onFeedback, disabled, active, busy, observations }: {
  nodes: RootHypothesis[]; onSource: (id:string)=>void; onFeedback: Feedback; disabled: boolean; active:boolean; busy:boolean;
  observations?: Record<string, string | undefined>;
}) {
  return <section id="tree" className="panel" aria-labelledby="tree-title">
    <header className="panel-title"><div className="title-icon"><ListTree size={18}/></div><h2 id="tree-title">Investigation tree</h2>
      {active && <span className="count">{nodes.length}</span>}</header>
    {nodes.length ? <div className="tree-list">{nodes.map(node => <details className="tree-node" key={node.node_id}>
      <summary><span className="rank">{String(node.rank).padStart(2,'0')}</span><span className="node-copy"><strong>{node.hypothesis}</strong>
        <span className="node-meta"><span className={'status '+node.status}>{labels[node.status]}</span><i/> {Math.round(node.confidence * 100)}% confidence</span></span>
        <ChevronDown size={16} className="chev"/></summary>
      <div className="node-body"><CheckDetail node={node} onSource={onSource} onFeedback={onFeedback} disabled={disabled} observation={observations?.[node.service]}/>
        {node.sub_hypotheses.length > 0 && <div className="subtree"><h4><GitBranch size={14}/>Follow-up checks</h4>
          {node.sub_hypotheses.map(child => <details className="subnode" key={child.node_id}>
            <summary><span className="node-copy"><strong>{child.hypothesis}</strong><span className={'status '+child.status}>{labels[child.status]}</span></span><ChevronDown size={15} className="chev"/></summary>
            <CheckDetail node={child} onSource={onSource} onFeedback={onFeedback} disabled={disabled} observation={observations?.[child.service]}/>
          </details>)}</div>}
      </div>
    </details>)}</div> : <Empty title={busy ? 'Building hypotheses…' : active ? 'No grounded hypotheses' : 'Verify possible causes'}>
      {active ? 'Refine the symptoms or logs to retrieve stronger evidence.' : 'Ranked hypotheses and cited read-only checks appear after an investigation.'}</Empty>}
  </section>
}
