import { ago, day, num } from '../format.js'

export const KINDS = { corte: 'Carretera cortada', nieve: 'Nieve o hielo', accidente: 'Accidente', retencion: 'Retención', obras: 'Obras', otros: 'Incidencia' }
const FROM = { dgt: 'DGT', sct: 'Servei Català de Trànsit' }
const SHORT = { dgt: 'DGT', sct: 'SCT' }

/** De hace mas de un mes se dice la fecha: asi se ve que no es de hoy. */
const since = (iso) => {
  const days = (Date.now() - new Date(iso)) / 86_400_000
  return days > 30 ? `desde ${day(iso.slice(0, 10), { month: 'short', year: 'numeric' })}` : `desde ${day(iso.slice(0, 10))}`
}

export function Incident({ item, where }) {
  return (
    <li className={`incident ${item.important ? 'hot' : ''}`}>
      <strong>{KINDS[item.type]}{item.road && ` en la ${item.road}`}{item.km > 0 && `, km ${num(item.km)}`}</strong>
      <span>{item.description}</span>
      <span className="small muted">{[where, item.place, since(item.started_at), item.sources.map((s) => SHORT[s]).join(' y ')].filter(Boolean).join(' · ')}</span>
    </li>
  )
}

/** Cortes y nieve arriba; lo demas, plegado. */
export function Incidents({ important, others, where, calm }) {
  return (
    <>
      {important.length > 0
        ? <ul className="incidents">{important.map((i) => <Incident key={i.id} item={i} where={where(i)} />)}</ul>
        : <p className="notice">{calm}</p>}
      {others.length > 0 && (
        <details className="more">
          <summary>Otras incidencias ({others.length}): obras, retenciones y demás</summary>
          <ul className="incidents">{others.map((i) => <Incident key={i.id} item={i} where={where(i)} />)}</ul>
        </details>
      )}
    </>
  )
}

export function TrafficFreshness({ sources }) {
  return (
    <p className="freshness">
      <span>Tráfico</span>
      {sources.map((s) => (
        <span key={s.source} className={s.stale ? 'old' : undefined}>
          {FROM[s.source]}: {s.updated_at ? ago(s.age_hours) : 'sin datos'}{s.stale && s.updated_at && ' (sin actualizar)'}
        </span>
      ))}
    </p>
  )
}

export const trafficMarker = (item, extra) => ({
  id: item.id, lat: item.lat, lon: item.lon, kind: item.important ? 'traffic hot' : 'traffic', text: item.important ? '!' : '',
  title: `${KINDS[item.type]}${item.road ? ` en la ${item.road}` : ''}: ${item.description}`, ...extra,
})
