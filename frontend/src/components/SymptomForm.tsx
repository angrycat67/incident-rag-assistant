import { useId } from 'react'
import { ArrowRight, ClipboardList, FlaskConical, LoaderCircle, Terminal, ChevronDown } from 'lucide-react'
import type { Service, SymptomInput } from '../api/client'
import { scenarios, matchingScenario } from '../api/scenarios'

export function SymptomForm({ input, onChange, services, onSubmit, busy, disabled, changed }: {
  input: SymptomInput; onChange: (v: SymptomInput) => void; services: Service[];
  onSubmit: () => void; busy: boolean; disabled: boolean; changed: boolean;
}) {
  const id = useId()
  return <section id="incident-details" className="panel intake" aria-labelledby={id}>
    <header className="panel-title"><div className="title-icon"><ClipboardList size={18}/></div><h2 id={id}>Incident details</h2></header>
    <form onSubmit={event => { event.preventDefault(); if (input.symptoms.trim()) onSubmit() }}>
      <div className="form-meta"><span><FlaskConical size={13}/>Sandbox</span></div>
      <label htmlFor={id+'scenario'}>Load an incident scenario</label>
      <div className="select-wrap"><select id={id+'scenario'} disabled={disabled || busy}
        value={matchingScenario(input)?.id ?? ''} onChange={event => {
          const scenario = scenarios.find(s => s.id === event.target.value)
          if (scenario) onChange({ service: scenario.service, symptoms: scenario.symptoms, logs: scenario.logs })
        }}>
        <option value="" disabled>Custom incident</option>
        {scenarios.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}
      </select><ChevronDown size={15}/></div>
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
