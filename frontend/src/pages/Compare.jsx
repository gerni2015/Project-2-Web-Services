import { useState } from 'react'
import { CrowdChart } from '../components/charts.jsx'
import { Bar, Field, Freshness, Load, Segmented } from '../components/ui.jsx'
import { REGIONS, dec, isoDay, litre, num } from '../format.js'
import { useApi, useSources, useTitle } from '../hooks.jsx'

// campo, titulo, unidad, maximo fijo, explicacion, fuente
const METRICS = [
  ['avg_slopes_open_pct', 'Pistas abiertas', ' %', 100, 'Media del periodo', 'pistas'],
  ['avg_snow_depth_cm', 'Espesor de nieve', ' cm', null, 'Media del periodo', 'meteo'],
  ['snowfall_per_resort_cm', 'Nieve caída', ' cm', null, 'Total del periodo en cada estación, de media', 'meteo'],
  ['avg_crowd_level', 'Gente', ' de 3', 3, 'Media del periodo, de 1 (poca) a 3 (mucha)', 'afluencia'],
  ['avg_diesel', 'Precio del diésel', '', null, 'Media del último día. De Andorra no hay precios', 'carburantes'],
]

export default function Compare() {
  const [from, setFrom] = useState(isoDay(-30))
  const [to, setTo] = useState(isoDay())
  const [region, setRegion] = useState('')
  const has = useSources()
  const valid = from && to && from <= to
  const range = `from=${from}&to=${to}`
  const regions = useApi(valid ? `/analytics/regions/compare?${range}` : null)
  const crowds = useApi(valid && has('afluencia') ? `/analytics/crowds-vs-snow?${range}${region && `&region=${region}`}` : null)
  useTitle('Comparar')
  return (
    <div className="page page-top">
      <h1>Comparar zonas</h1>
      <div className="filters">
        <Field label="Desde" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
        <Field label="Hasta" type="date" value={to} min={from} max={isoDay()} onChange={(e) => setTo(e.target.value)} />
      </div>
      {!valid && <p className="notice bad" role="alert">Elige una fecha inicial anterior a la final.</p>}
      <Load state={regions}>{(data) => (<>
        <div className="compare">{METRICS.filter((m) => has(m[5])).map(([key, title, unit, fixed, note, source]) => {
          const max = fixed ?? Math.max(...data.regions.map((r) => r[key] ?? 0), 1)
          const gaps = data.regions.filter((r) => r.coverage_pct[source] < 90)
          return (
            <div key={key}>
              <h2>{title}</h2>
              <p className="small muted">{note}</p>
              <ul>{data.regions.map((r) => (
                <li key={r.region}><span>{r.name}</span><Bar value={r[key]} max={max} /><span className="value num">{key === 'avg_diesel' && r[key] != null ? litre(r[key]) : dec(r[key], unit)}</span></li>
              ))}</ul>
              {gaps.length > 0 && <p className="small muted">Faltan datos: {gaps.map((r) => `${r.name} tiene el ${r.coverage_pct[source]} % de los días`).join('; ')}.</p>}
            </div>
          )
        })}</div>
        <Freshness sources={data.sources} />
      </>)}</Load>
      {has('afluencia') && <section>
        <h2>¿Se llena más después de nevar?</h2>
        <p className="prose muted">Gente que hubo cada día, según lo que nevó el día anterior.</p>
        <div className="filters"><Segmented legend="Zona" name="zone" value={region} onChange={setRegion} options={[['', 'Todas'], ...Object.entries(REGIONS)]} /></div>
        <Load state={crowds}>{(data) => (data.paired_days === 0 ? <p className="notice">No hay datos de afluencia en estas fechas.</p> : (
          <div style={{ maxWidth: '52rem' }}>
            <CrowdChart groups={data.groups} />
            <p className="small muted" style={{ marginTop: '0.8rem' }}>
              Cuenta cada día de cada estación: {num(data.paired_days)} en total.
              {data.missing.afluencia_days > 0 && ` Faltan ${num(data.missing.afluencia_days)} sin dato de gente.`}
            </p>
          </div>
        ))}</Load>
      </section>}
    </div>
  )
}
