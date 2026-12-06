import { useId } from 'react'
import { ArrowRight, Check, ClipboardList, FlaskConical, LoaderCircle, RotateCcw, Terminal, ChevronDown } from 'lucide-react'
import { sample, type Service, type SymptomInput } from '../api/client'

export function SymptomForm({ input, onChange, services, onSubmit, busy, onSample, disabled, changed }: {
  input: SymptomInput; onChange: (v: SymptomInput) => void; services: Service[];
  onSubmit: () => void; busy: boolean; onSample: () => void; disabled: boolean; changed: boolean;
}) {
  const id = useId()
  const hasSample = input.service === sample.service && input.symptoms === sample.symptoms && input.logs === sample.logs
  return <section className="panel intake" aria-labelledby={id}>
    <header className="panel-title"><div className="title-icon"><ClipboardList size={18}/></div><h2 id={id}>Incident details</h2></header>
    <form onSubmit={event => { event.preventDefault(); if (input.symptoms.trim()) onSubmit() }}>
      <div className="form-meta"><span><FlaskConical size={13}/>Sandbox</span>
        {hasSample ? <small className="sample-tag"><Check size={13}/>Sample incident</small> :
          <button type="button" className="text-button" onClick={onSample} disabled={busy}><RotateCcw size={13}/>Load sample</button>}</div>
      <label htmlFor={id+'service'}>Reported service</label>
      <div className="select-wrap"><select id={id+'service'} value={input.service} required disabled={disabled || busy}
        onChange={event => onChange({...input, service: event.target.value})}>
        {services.length ? services.map(s => <option key={s.service}>{s.service}</option>) : <option value={input.service}>{input.service || 'Loading services…'}</option>}
      </select><ChevronDown size={15}/></div>
      <label htmlFor={id+'symptoms'}>Symptoms</label>
      <textarea id={id+'symptoms'} required maxLength={4000} value={input.symptoms} rows={3} disabled={busy}
        placeholder="Describe the errors or unexpected behavior." onChange={e => onChange({...input, symptoms: e.target.value})}/>
      <label htmlFor={id+'logs'}><Terminal size={15}/>Log excerpts <span>Optional</span></label>
      <textarea className="log-input" id={id+'logs'} rows={4} maxLength={12000} value={input.logs} disabled={busy}
        spellCheck={false} placeholder={'00:00 service first event\n+02m15s service next event'}
        onChange={e => onChange({...input, logs:e.target.value})}/>
      {changed && <p className="form-note">Run the investigation to update the evidence for these details.</p>}
      <button className="primary w-full" type="submit" disabled={busy || disabled || !input.symptoms.trim() || !input.service}>
        {busy ? <><LoaderCircle size={16} className="spin"/>Investigating…</> : <>Run investigation<ArrowRight size={17}/></>}
      </button>
    </form>
  </section>
}
