import { useEffect, useState } from 'react'
import { AlertTriangle, ArrowDownToLine, ArrowUpRight, BookOpen, CircleAlert, FlaskConical, LockKeyhole, Network, RotateCcw } from 'lucide-react'
import { api, ApiError, sample, type Decision, type Mode, type Service, type SymptomInput, type Workspace } from './api/client'
import { ServiceMapBanner } from './components/ServiceMapBanner'
import { SymptomForm } from './components/SymptomForm'
import { ComparableCases } from './components/ComparableCases'
import { ConflictAlerts } from './components/ConflictAlerts'
import { InvestigationTree } from './components/InvestigationTree'
import { EscalationModal } from './components/EscalationModal'
import { SourceDialog } from './components/SourceDialog'
import { matchingScenario } from './api/scenarios'

const storageKey = 'incident-atlas.session'
function remember(id:string) { try { sessionStorage.setItem(storageKey,id) } catch { /* Storage may be disabled. */ } }
function savedSession() { try { return sessionStorage.getItem(storageKey) } catch { return null } }
function message(e:unknown) { return e instanceof Error ? e.message : 'Could not complete the request. Try again.' }
function draftFrom(state:Workspace) {
  const {service,symptoms,logs} = state.incident_context
  return {service,symptoms,logs}
}
export default function App() {
  const [services,setServices] = useState<Service[]>([])
  const [input,setInput] = useState<SymptomInput>(sample)
  const [workspace,setWorkspace] = useState<Workspace|null>(null)
  const [mode,setMode] = useState<Mode|null>(null)
  const [starting,setStarting] = useState(true)
  const [running,setRunning] = useState(false)
  const [updating,setUpdating] = useState(false)
  const [failure,setFailure] = useState('')
  const [attempt,setAttempt] = useState(0)
  const [source,setSource] = useState<string|null>(null)
  const [report,setReport] = useState(false)
  const [notice,setNotice] = useState('')
  useEffect(() => {
    let active=true
    async function start() {
      setStarting(true); setFailure('')
      try {
        const [catalog,health] = await Promise.all([api.services(),api.health()])
        if (!active) return
        setServices(catalog.services); setMode(health.mode)
        let restored:Workspace|null=null
        const id=savedSession()
        if (id) {
          try { restored=await api.restore(id) }
          catch(e) { if (!(e instanceof ApiError) || e.status !== 404) throw e }
        }
        if (!active) return
        if (!restored && health.mode === 'demo') {
          setRunning(true)
          restored=await api.investigate(sample)
        }
        if (active && restored) {
          remember(restored.session_id); setInput(draftFrom(restored)); setWorkspace(restored)
        }
      } catch (e) { if (active) setFailure(message(e)) }
      finally { if (active) { setStarting(false);setRunning(false) } }
    }
    void start()
    return () => { active=false }
  },[attempt])

  async function investigate() {
    setFailure('');setNotice('');setRunning(true)
    try {
      const result=await api.investigate({...input,symptoms:input.symptoms.trim()})
      setWorkspace(result); setInput(draftFrom(result)); remember(result.session_id)
      setNotice('Investigation updated.')
    } catch(e) { setFailure(message(e)) }
    finally { setRunning(false) }
  }
  async function feedback(id:string,decision:Decision,notes:string,output:string) {
    if (!workspace) return
    setUpdating(true); setNotice('')
    try {
      setWorkspace(await api.feedback(workspace.session_id,id,decision,notes,output))
      setNotice(decision === 'ruled_out' ? 'Hypothesis ruled out. Evidence and checks updated.' : 'Finding confirmed. Follow-up checks updated.')
    } finally { setUpdating(false) }
  }
  const current=workspace?.incident_context
  const changed=!!current && (current.service!==input.service || current.logs!==input.logs || current.symptoms!==input.symptoms)
  const mapped=services.find(s=>s.service===(current?.service ?? input.service))
  const busy=starting || running || updating
  return <div className="shell">
    <a href="#workspace" className="skip">Skip to workspace</a>
    <header className="topbar"><div className="topbar-inner">
      <a href="#workspace" className="brand" aria-label="Incident Atlas workspace"><img alt="" src="/atlas.svg"/>Incident Atlas</a>
      <div className="bar-rule"/><nav aria-label="Workspace navigation"><a href="#workspace">Workspace</a><a href="#evidence">Evidence</a><a href="#tree">Hypotheses</a></nav>
      <div className="bar-status"><span className="readonly"><LockKeyhole size={13}/>Read-only</span><span className="env"><i/>{mode === 'demo' ? 'Demo mode' : mode === 'live' ? 'Live mode' : 'Connecting'}</span></div>
    </div></header>
    <main id="workspace">
      <div className="page-head"><div><h1>Investigation workspace</h1>
        <p>Trace an incident through service dependencies, past cases and runbooks.</p></div>
        <button className="export" disabled={!workspace || busy} onClick={()=>setReport(true)}><ArrowDownToLine size={16}/>Escalation report</button>
      </div>
      {failure && <div className="warning error-banner" role="alert"><CircleAlert size={17}/><span>{failure}</span>
        <button onClick={()=>services.length ? void investigate() : setAttempt(n=>n+1)} disabled={busy}><RotateCcw size={13}/>Retry</button></div>}
      <ServiceMapBanner service={mapped}/>
      <div className="work-grid">
        <div className="left-col"><SymptomForm input={input} onChange={setInput} services={services} onSubmit={()=>void investigate()}
          busy={running} disabled={starting || updating || !services.length} changed={changed}/>
          {workspace && <ConflictAlerts alerts={workspace.conflict_alerts} onSource={setSource}/>}
        </div>
        <div className="right-col">
          {workspace?.cross_env_fallback_warning && <div className="warning"><FlaskConical size={18}/><div><strong>Cross-environment fallback</strong><p>Sandbox precedent was limited. Any production evidence is labeled and may reflect a different service setup.</p></div></div>}
          {workspace?.low_precedent_warning && <div className="warning"><AlertTriangle size={18}/><div><strong>Low historical precedent</strong><p>This incident may be novel. Verify each hypothesis against current observations.</p></div></div>}
          <ComparableCases key={workspace?.session_id ?? 'draft'} cases={workspace?.comparable_cases ?? []} onSource={setSource} active={!!workspace} busy={running}/>
          <InvestigationTree key={'tree-'+(workspace?.session_id ?? 'draft')} nodes={workspace?.investigation_tree ?? []}
            observations={current ? matchingScenario(current)?.observations : undefined}
            onSource={setSource} onFeedback={feedback} disabled={busy} active={!!workspace} busy={running}/>
        </div>
      </div>
      <div className="sr-only" role="status">{running ? 'Retrieving evidence and generating hypotheses.' : updating ? 'Applying feedback and updating investigation.' : notice}</div>
      <footer><span><Network size={13}/>Incident Atlas</span><span><BookOpen size={13}/>{mode === 'demo' ? 'Local demo engine' : mode === 'live' ? 'Live retrieval engine' : 'API connection pending'}</span></footer>
    </main>
    {source && workspace && <SourceDialog chunk={source} session={workspace.session_id} onClose={()=>setSource(null)}/>}
    {report && workspace && <EscalationModal state={workspace} onClose={()=>setReport(false)}/>}
    <a href="#workspace" className="mobile-top"><ArrowUpRight size={15}/>Back to workspace</a>
  </div>
}
