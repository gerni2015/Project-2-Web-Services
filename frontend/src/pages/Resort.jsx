import { useState } from 'react'
import { Link, NavLink, useParams } from 'react-router-dom'
import { CitySelect, FuelSelect, useCar } from '../components/car.jsx'
import { SnowSlopesChart } from '../components/charts.jsx'
import Map, { placeMarker, resortMarker } from '../components/Map.jsx'
import { Incidents, TrafficFreshness, trafficMarker } from '../components/traffic.jsx'
import { Bar, ErrorNotice, Field, Freshness, Light, Load, Select } from '../components/ui.jsx'
import { AVALANCHE, CALENDAR, CROWD, REGIONS, day, dec, eur, isoDay, litre, longDay, num } from '../format.js'
import { useApi, useFavorites, useSources, useTitle } from '../hooks.jsx'

export default function Resort() {
  const { id, tab } = useParams()
  return <Detail key={id} id={encodeURIComponent(id)} tab={tab} />
}

const TABS = [['', 'Resumen'], ['pistas', 'Pistas'], ['tiempo', 'Tiempo'], ['llegar', 'Cómo llegar']]

function Detail({ id, tab = '' }) {
  const now = useApi(`/analytics/resorts/${id}/conditions`)
  const favorites = useFavorites()
  const has = useSources()
  useTitle(now.data?.resort.name)
  if (!now.data) return <div className="page page-top"><Load state={now} /></div>
  const { resort, light, slopes, weather, crowd_level, sources } = now.data
  return (
    <>
      <div className="band"><div>
        <p>{REGIONS[resort.region]}, de {num(resort.base_m)} a {num(resort.top_m)} m</p>
        <h1>{resort.name}</h1>
        {has('pistas') && <p><Light item={now.data} /></p>}
        {!has('pistas') && <p>No sabemos si está abierta hoy: míralo en su web.</p>}
        {has('pistas') && light.reasons[0] !== 'Cerrada' && <p>{light.reasons.join('. ')}.</p>}
        <p><button type="button" className="btn plain" onClick={() => favorites.toggle(resort.id)}>
          <span className="fav-star" aria-hidden="true">{favorites.has(resort.id) ? '★' : '☆'}</span> {favorites.has(resort.id) ? 'Quitar de favoritas' : 'Guardar en favoritas'}
        </button></p>
        <ErrorNotice error={favorites.error} />
      </div></div>
      <div className="page">
        <ErrorNotice error={now.error} retry={now.reload} />
        <nav className="tabs" aria-label="Apartados de la estación">
          {TABS.map(([path, text]) => <NavLink key={path} end to={`/estacion/${id}${path && `/${path}`}`}>{text}</NavLink>)}
        </nav>
        {tab === 'pistas' && <Slopes item={now.data} />}
        {tab === 'tiempo' && <><Forecast id={id} /><WeatherSource /><History id={id} /></>}
        {tab === 'llegar' && <Trip id={id} item={now.data} />}
        {!['pistas', 'tiempo', 'llegar'].includes(tab) && <><dl className="facts">
          {has('pistas') && <Fact label="Pistas abiertas" value={slopes?.slopes_open} note={slopes && `de ${slopes.slopes_total}`} />}
          {has('pistas') && <Fact label="Remontes abiertos" value={slopes?.lifts_open} note={slopes && `de ${slopes.lifts_total}`} />}
          <Fact label="Espesor de nieve" value={weather?.snow_depth_cm} unit=" cm" note={weather && `${dec(weather.snowfall_cm)} cm nuevos hoy`} />
          <Fact label="Temperatura máxima" value={weather?.temp_max_c} unit=" °C" note={weather && `mínima de ${num(weather.temp_min_c)} °C`} />
          <Fact label="Viento máximo" value={weather?.wind_max_kmh} unit=" km/h" />
          {has('afluencia') && <Fact label="Gente hoy" value={CROWD[crowd_level]} />}
        </dl>
        <Freshness sources={sources} />
        {has('pistas') && <SlopesSource credits={slopes?.credits} />}
        <WeatherSource />
        <BestDay id={id} /></>}
      </div>
    </>
  )
}

const WeatherSource = () => (
  <p className="small muted">
    Nieve y tiempo de <a href="https://open-meteo.com/">Open-Meteo</a>, calculados a media altura. El espesor puede no coincidir con el parte de la estación.
  </p>
)

const host = (url) => {
  try { return new URL(url).hostname.replace(/^www\./, '') } catch { return url }
}

const SlopesSource = ({ credits }) => (
  <p className="small muted">
    Pistas, remontes y aludes de <a href="https://liftradar.eu">LiftRadar</a> (CC BY 4.0)
    {credits?.length ? <>, a partir de {credits.map((url, i) => (
      <span key={url}>{i > 0 && ', '}<a href={url}>{host(url)}</a></span>
    ))}</> : ''}. Los km abiertos pueden ser una estimación.
  </p>
)

const Fact = ({ label, value, unit, note }) => (
  <div>
    <dt>{label}</dt>
    {value == null ? <dd className="none">Sin dato</dd>
      : <dd>{typeof value === 'number' ? num(value, unit) : value}{note && <small>{note}</small>}</dd>}
  </div>
)

function Slopes({ item }) {
  const { resort, slopes, sources } = item
  const known = useSources()('pistas')
  return (
    <>
      {known && <dl className="facts">
        <Fact label="Pistas abiertas" value={slopes?.slopes_open} note={slopes && `de ${slopes.slopes_total}`} />
        <Fact label="Parte abierta" value={slopes?.slopes_open_pct} unit=" %" />
        <Fact label="Remontes abiertos" value={slopes?.lifts_open} note={slopes && `de ${slopes.lifts_total}`} />
        <Fact label="Km abiertos" value={slopes?.slopes_open_km} unit=" km" note={slopes?.slopes_total_km != null && `de ${num(slopes.slopes_total_km)} km`} />
        <Fact label="Peligro de aludes" value={AVALANCHE[slopes?.avalanche_level]} note={slopes?.avalanche_level && `${slopes.avalanche_level} de 5`} />
      </dl>}
      <Freshness sources={sources.slice(0, 1)} />
      {known && <SlopesSource credits={slopes?.credits} />}
      <section>
        <h2>Plano de pistas</h2>
        <p className="prose">Pistas dibujadas con su color de dificultad: verde, azul, roja y negra. Acércate para ver los nombres.</p>
        <div style={{ marginTop: '1rem' }}>
          <Map pistes label={`Plano de pistas de ${resort.name}`} view={[[resort.lat, resort.lon]]} />
        </div>
        <p className="small muted" style={{ marginTop: '0.6rem' }}>El plano no dice qué pistas están abiertas hoy{known && ': solo sabemos cuántas'}.</p>
      </section>
    </>
  )
}

function Forecast({ id }) {
  const state = useApi(`/analytics/resorts/${id}/best-day?days=7`)
  return (
    <section style={{ marginTop: '1.5rem' }}>
      <h2>Próximos 7 días</h2>
      <Load state={state}>{(data) => (
        <div className="scroll">
          <table>
            <thead><tr><th>Día</th><th className="r">Nieve nueva</th><th className="r">Espesor</th><th className="r">Temperatura</th><th className="r">Viento</th></tr></thead>
            <tbody>{data.days.map(({ date, weather: w }) => (
              <tr key={date}>
                <td>{day(date, { weekday: 'long', day: 'numeric' })}</td>
                {w ? <>
                  <td className="r">{dec(w.snowfall_cm, ' cm')}</td><td className="r">{num(w.snow_depth_cm, ' cm')}</td>
                  <td className="r">{num(w.temp_min_c)} a {num(w.temp_max_c)} °C</td><td className="r">{num(w.wind_max_kmh, ' km/h')}</td>
                </> : <td colSpan="4" className="muted">Sin previsión</td>}
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}</Load>
    </section>
  )
}

const PARTS = [['snow_depth', 'Espesor de nieve', 35], ['fresh_snow', 'Nieve nueva en 48 h', 30], ['wind', 'Poco viento', 20], ['crowd', 'Día laborable', 15]]

function BestDay({ id }) {
  const state = useApi(`/analytics/resorts/${id}/best-day?days=7`)
  const [picked, setPicked] = useState(null)
  return (
    <section>
      <h2>Qué día ir</h2>
      <Load state={state}>{(data) => {
        if (!data.best) return <p className="notice">No hay previsión para los próximos días.</p>
        const chosen = data.days.find((d) => d.date === (picked ?? data.best))
        return (
          <>
            <p>El mejor de los próximos siete días es el <strong>{longDay(data.best)}</strong>.{data.open_now === false && ' Ten en cuenta que ahora la estación está cerrada.'}</p>
            <div className="days">{data.days.map((d) => (
              <button type="button" key={d.date} className={`day${d.date === data.best ? ' best' : ''}`} aria-pressed={d === chosen} onClick={() => setPicked(d.date)}>
                <span className="col"><b>{d.score ?? '?'}</b><i style={{ height: `calc((100% - 1.9rem) * ${(d.score ?? 0) / 100})` }} /></span>
                <span>
                  <strong>{day(d.date, { weekday: 'short', day: 'numeric' })}</strong>
                  <span className="small muted" style={{ display: 'block' }}>{d.weather ? <>{dec(d.weather.snowfall_cm)} cm<br />{num(d.weather.wind_max_kmh)} km/h</> : 'Sin previsión'}</span>
                </span>
              </button>
            ))}</div>
            <div className="points">
              <div>
                <p><strong>{longDay(chosen.date)}: {chosen.score == null ? 'sin nota' : `${chosen.score} de 100`}</strong></p>
                <p className="small muted">{CALENDAR[chosen.expected_crowd]}. Los laborables puntúan más porque suele haber menos gente.</p>
              </div>
              {PARTS.map(([key, label, max]) => (
                <div key={key} className="small">
                  {label}: <span className="num">{chosen.points[key] == null ? 'sin dato' : `${dec(chosen.points[key])} de ${max}`}</span>
                  <Bar value={chosen.points[key]} max={max} />
                </div>
              ))}
            </div>
          </>
        )
      }}</Load>
    </section>
  )
}

function History({ id }) {
  const slopes = useSources()('pistas')
  const [days, setDays] = useState('30')
  const state = useApi(`/analytics/snow-vs-open-slopes?resort_id=${id}&from=${isoDay(-days)}&to=${isoDay()}`)
  return (
    <section>
      <div className="row">
        <h2>{slopes ? 'Nieve y pistas abiertas' : 'Cómo ha ido la nieve'}</h2>
        <Select label={<span className="sr">Periodo</span>} value={days} onChange={(e) => setDays(e.target.value)}
          options={[['14', 'Últimas 2 semanas'], ['30', 'Últimos 30 días'], ['90', 'Últimos 3 meses']]} />
      </div>
      <Load state={state}>{(data) => (
        <>
          {slopes && <p className="prose">{explain(data.correlation)}</p>}
          <SnowSlopesChart data={data} />
          {slopes && data.missing.meteo.length + data.missing.pistas.length > 0 && (
            <p className="small muted" style={{ marginTop: '0.8rem' }}>Días sin dato en este periodo: {data.missing.meteo.length} de nieve y {data.missing.pistas.length} de pistas.</p>
          )}
        </>
      )}</Load>
    </section>
  )
}

function explain(r) {
  if (r == null) return 'No se puede saber si van a la par: faltan días con los dos datos, o alguno no ha cambiado en todo el periodo.'
  const value = r.toLocaleString('es-ES')
  if (r >= 0.7) return `Van muy a la par: con más nieve, abren más pistas (correlación de ${value} sobre 1).`
  if (r >= 0.3) return `Van algo a la par, pero la nieve no lo explica todo (correlación de ${value} sobre 1).`
  if (r > -0.3) return `No se ve relación entre la nieve y las pistas en este periodo (correlación de ${value}).`
  return `Van al revés en este periodo: con más nieve hubo menos pistas abiertas (correlación de ${value}).`
}

function Trip({ id, item }) {
  const [car] = useCar()
  const has = useSources()
  const [form, setForm] = useState({ origin: car.city, fuel: car.fuel, consumption: car.consumption, people: car.people, km: '' })
  const between = (value, min, max) => value >= min && value <= max
  const valid = between(form.consumption, 2, 30) && between(form.people, 1, 9) && (form.km === '' || between(form.km, 1, 2000))
  const sent = Object.fromEntries(Object.entries(form).filter(([, value]) => value !== ''))
  const state = useApi(valid ? `/analytics/trip-cost?resort_id=${id}&${new URLSearchParams(sent)}` : null)
  const set = (key) => (event) => setForm({ ...form, [key]: event.target.value })
  return (
    <section style={{ marginTop: '1.5rem' }}>
      <div className="row"><h2>{has('carburantes') ? 'Cuánto cuesta ir en coche' : 'Ir en coche'}</h2><Link className="btn" to={`/ruta?estacion=${id}`}>{has('carburantes') ? 'Calcular mi ruta y dónde repostar' : 'Ver mi ruta'}</Link></div>
      <div className="split">
        <div className="form">
          <CitySelect value={form.origin} onChange={set('origin')} />
          <div className="two">
            <FuelSelect value={form.fuel} onChange={set('fuel')} />
            <Field label="Litros cada 100 km" type="number" min="2" max="30" step="0.1" value={form.consumption} onChange={set('consumption')} />
          </div>
          <div className="two">
            <Field label="Personas" type="number" min="1" max="9" value={form.people} onChange={set('people')} />
            <Field label="Km de ida" type="number" min="1" max="2000" value={form.km} onChange={set('km')} placeholder="Estimar" />
          </div>
          {!valid && <p className="field-error small" role="alert">Revisa los números: de 2 a 30 litros, de 1 a 9 personas y hasta 2.000 km.</p>}
        </div>
        <div><Load state={state}>{(data) => (
          !has('carburantes') ? (
            <>
              <p className="price">{num(data.distance.one_way_km)} km de ida</p>
              <p>Ida y vuelta son {num(data.distance.round_trip_km)} km y {dec(data.litres)} litros.</p>
              {data.distance.estimated && <p className="small muted">La distancia es una estimación.</p>}
            </>
          ) : data.total_eur == null ? <p className="notice">No hay precios de gasolina guardados cerca de esta estación.</p> : (
            <>
              <p className="price">{eur(data.per_person_eur)} por persona</p>
              <p>{eur(data.total_eur)} en total, ida y vuelta: {num(data.distance.round_trip_km)} km y {dec(data.litres)} litros a {litre(data.avg_price_per_litre)} de media.</p>
              <p className="small muted">{data.distance.estimated && 'La distancia es una estimación: pon los km si los sabes. '}Sin peajes. {data.notes.join(' ')}</p>
              <h3 style={{ margin: '1.4rem 0 0.2rem' }}>Las más baratas cerca de la estación</h3>
              <table><tbody>{data.cheapest.map((s) => (
                <tr key={s.brand + s.town}>
                  <td>{s.brand}<div className="small muted">{s.town}, a {num(s.distance_km)} km en línea recta</div></td>
                  <td className="r"><strong>{litre(s.price)}</strong></td>
                </tr>
              ))}</tbody></table>
              <Freshness sources={data.sources.slice(0, 1)} />
            </>
          )
        )}</Load></div>
      </div>
      {has('trafico') && <Access id={id} item={item} has={has} />}
      {!has('trafico') && <div style={{ marginTop: '2rem' }}>
        <Map label={`Dónde está ${item.resort.name}`} markers={[(has('pistas') ? resortMarker : placeMarker)(item)]} view={[[item.resort.lat - 0.35, item.resort.lon - 0.5], [item.resort.lat + 0.2, item.resort.lon + 0.5]]} />
      </div>}
    </section>
  )
}

/** Avisos de trafico en los accesos, con su mapa. */
function Access({ id, item, has }) {
  const state = useApi(`/analytics/resorts/${id}/access`)
  const data = state.data
  return (
    <section style={{ marginTop: '2rem' }}>
      <h2>Cómo están las carreteras</h2>
      <p className="prose">Incidencias de tráfico a menos de 40 km del acceso, de la DGT y del Servei Català de Trànsit.</p>
      <Load state={state}>{(d) => (
        <>
          {d.notes.map((n) => <p key={n} className="notice">{n}</p>)}
          <Incidents important={d.important} others={d.others} where={(i) => `a ${num(i.distance_km)} km`}
            calm="Sin avisos de carreteras cortadas ni de nieve cerca del acceso." />
          <TrafficFreshness sources={d.sources} />
        </>
      )}</Load>
      <div style={{ marginTop: '1.2rem' }}>
        <Map label={`Dónde está ${item.resort.name} y sus avisos de tráfico`}
          markers={[(has('pistas') ? resortMarker : placeMarker)(item), ...(data?.important ?? []).map((i) => trafficMarker(i))]}
          view={[[item.resort.lat - 0.35, item.resort.lon - 0.5], [item.resort.lat + 0.2, item.resort.lon + 0.5]]} />
      </div>
    </section>
  )
}
