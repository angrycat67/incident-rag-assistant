import { useState, useEffect } from 'react'
import { FileText, LoaderCircle } from 'lucide-react'
import { api, type Source } from '../api/client'
import { Dialog } from './Dialog'

export function SourceDialog({chunk, session, onClose}: {chunk:string; session:string; onClose:()=>void}) {
  const [source,setSource] = useState<Source | null>(null)
  const [error,setError] = useState('')
  const [attempt,setAttempt] = useState(0)
  useEffect(() => {
    let active=true
    setError(''); setSource(null)
    api.source(session,chunk).then(s => {if (active) setSource(s)}).catch(e => {if (active) setError(e.message)})
    return () => { active=false }
  },[session,chunk,attempt])
  return <Dialog title="Source evidence" onClose={onClose} wide>
    {source ? <><div className="detail-meta"><FileText size={15}/><span>{source.doc_id}</span><span>{source.doc_type}</span><span>{source.env}</span></div>
      <h3 className="detail-title">{source.title}</h3><p className="source-ref">{source.service} · {source.chunk_id}</p>
      <pre className="source-text">{source.parent_text}</pre></> : error ? <div className="inline-error" role="alert">{error} <button className="text-button" onClick={()=>setAttempt(n=>n+1)}>Retry</button></div> :
      <p className="loading-line"><LoaderCircle size={16} className="spin"/>Loading source…</p>}
  </Dialog>
}
