import { useEffect, useState } from 'react'
import { Download, LoaderCircle, Users } from 'lucide-react'
import { api, type Workspace } from '../api/client'
import { Dialog } from './Dialog'

export function EscalationModal({ state, onClose }: { state: Workspace; onClose: ()=>void }) {
  const [format,setFormat] = useState<'markdown'|'json'>('markdown')
  const [report,setReport] = useState('')
  const [error,setError] = useState('')
  const [attempt,setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    setReport(''); setError('')
    api.report(state.session_id,format).then(result => {
      if (active) setReport(format === 'json' ? JSON.stringify(JSON.parse(result),null,2) : result)
    }).catch(e => { if (active) setError(e.message) })
    return () => { active=false }
  },[state.session_id,format,attempt])
  function download() {
    const url = URL.createObjectURL(new Blob([report],{type:format === 'json' ? 'application/json' : 'text/markdown;charset=utf-8'}))
    const link = document.createElement('a')
    link.href=url; link.download='incident-'+state.session_id+'.'+(format === 'json' ? 'json':'md')
    link.click(); setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <Dialog title="Escalation report" onClose={onClose} wide>
    <div className="report-team"><Users size={16}/><span>{state.incident_context.owning_team}</span><span className="badge">{state.incident_context.service_tier}</span></div>
    <div className="report-options"><label htmlFor="report-format">Export format</label>
      <select id="report-format" value={format} onChange={e=>{setReport('');setFormat(e.target.value as typeof format)}}><option value="markdown">Markdown (.md)</option><option value="json">JSON (.json)</option></select></div>
    {error ? <div role="alert" className="inline-error">{error} <button className="text-button" onClick={()=>setAttempt(n=>n+1)}>Retry</button></div> :
      report ? <pre className="report-preview">{report}</pre> : <p className="loading-line"><LoaderCircle size={16} className="spin"/>Preparing report…</p>}
    <div className="dialog-actions"><button className="primary" disabled={!report} onClick={download}><Download size={16}/>Download report</button></div>
  </Dialog>
}
