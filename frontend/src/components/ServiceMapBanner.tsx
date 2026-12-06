import { CircuitBoard, Database, Fingerprint, GitFork, Layers3, Network, Server, Workflow } from 'lucide-react'
import type { Service } from '../api/client'

function ServiceIcon({ name, size = 15 }: { name: string; size?: number }) {
  const Icon = name.startsWith('postgres') || name.startsWith('redis') ? Database :
    name.startsWith('auth') ? Fingerprint : name.includes('worker') ? Workflow : Server
  return <Icon size={size} aria-hidden="true" />
}

export function ServiceMapBanner({ service }: { service?: Service }) {
  return <section className="topology" aria-labelledby="map-title">
    <div className="topology-info">
      <div className="topology-title"><Network size={17}/><h2 id="map-title">Service topology</h2></div>
      <div className="map-service">{service?.service ?? 'Service map'}</div>
      <div className="map-metadata">
        {service ? <><span><Layers3 size={14}/>{service.tier}</span><i/><span>{service.team}</span></> :
          <span>Waiting for the service catalog</span>}
      </div>
    </div>
    {service && <div className={'map-diagram'+(service.depends_on.length ? '' : ' is-terminal')} aria-label={service.service + ' and its direct dependencies'}>
      <div className="map-root"><span className="map-caption"><CircuitBoard size={11}/>Reported service</span>
        <div className="root-box"><ServiceIcon name={service.service}/>{service.service}</div>
      </div>
      {service.depends_on.length > 0 && <span className="map-link" aria-hidden="true"/>}
      <div className="dep-group">
        <div className="map-caption"><GitFork size={11}/>Direct dependencies</div>
        {service.depends_on.length ? <ul>{service.depends_on.map(dep =>
          <li key={dep}><span><ServiceIcon name={dep}/>{dep}</span></li>)}</ul> :
          <div className="dep-empty">None mapped</div>}
      </div>
    </div>}
  </section>
}
