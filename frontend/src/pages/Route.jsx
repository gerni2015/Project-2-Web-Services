import { useEffect, useRef, useState } from 'react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { CitySelect, FuelSelect, carBody, isElectric, stopSource, useCar } from '../components/car.jsx'
import Map, { placeMarker, resortMarker } from '../components/Map.jsx'
import { Incidents, TrafficFreshness, trafficMarker } from '../components/traffic.jsx'
import { ErrorNotice, Freshness, Light, Select } from '../components/ui.jsx'
import { CROWD, FAST_KW, duration, kw, litre, num } from '../format.js'
import { resortOptions, useAuth, useFavorites, useTitle, useSources } from '../hooks.jsx'

const GEO_ERRORS = {
  1: 'No has dado permiso para usar tu ubicación. Elige una ciudad de salida.',
  2: 'No se ha podido encontrar tu ubicación. Elige una ciudad de salida.',
  3: 'Tu ubicación está tardando demasiado. Vuelve a probar o elige una ciudad.',
}

function locate() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) return reject(new Error(GEO_ERRORS[2]))
    navigator.geolocation.getCurrentPosition(
      // Tres decimales son unos 100 metros: suficiente para la ruta, sin dar el portal exacto.
      ({ coords }) => resolve({ lat: Math.round(coords.latitude * 1000) / 1000, lon: Math.round(coords.longitude * 1000) / 1000 }),
      (error) => reject(new Error(GEO_ERRORS[error.code] ?? GEO_ERRORS[2])),
      { timeout: 10000, maximumAge: 60000 },
    )
  })
}

export default function Route() {
  const has = useSources()
  const overview = useOutletContext()
  const { user, setUser } = useAuth()
  const options = resortOptions(overview.data, useFavorites())
  const [params] = useSearchParams()
  const [car, setCar] = useCar()
  const [chosen, setChosen] = useState(params.get('estacion') ?? '')
  const [position, setPosition] = useState(null)
  const [geo, setGeo] = useState({})
  const [state, setState] = useState({})
  const turn = useRef(0)
  const resort = chosen || options[0]?.[0]
  useTitle('Mi ruta')

  const calculate = async (from = position) => {
    const mine = ++turn.current
    setState((s) => ({ ...s, busy: true, error: null }))
    const { city, fuel } = carBody(car)
    try {
      const data = await api('/analytics/route', {
        method: 'POST', body: { resort_id: resort, fuel, ...(from ? { position: from } : { city }) } })
      if (mine === turn.current) setState({ data, from: from ? { position: from } : { city } })
    } catch (error) {
      if (mine === turn.current) setState({ error })
    }
  }
  const useMyPosition = async () => {
    setGeo({ busy: true })
    try {
      setPosition(await locate())
      setGeo({})
    } catch (error) {
      setGeo({ error })
    }
  }
  // Si se llega desde otra pantalla con la estacion elegida, se calcula sin pulsar nada.
  useEffect(() => { if (params.get('estacion')) calculate() }, []) // eslint-disable-line

  const saveCar = async () => {
    try {
      setUser(await api(`/users/${user.id}`, { method: 'PUT', body: { car: carBody(car) } }))
    } catch (error) {
      setState((s) => ({ ...s, error }))
    }
  }
  const changed = user && JSON.stringify(carBody(car)) !== JSON.stringify(user.car && carBody(user.car))

  return (
    <div className="page page-top">
      <h1>Mi ruta</h1>
      <p className="prose">Te dice cuánto se tarda, por dónde se va{has('trafico') && ', qué avisos de tráfico hay'} y dónde parar a {isElectric(car.fuel) ? 'cargar' : 'repostar'} por el camino.</p>
      <div className="split">
        <form className="form" onSubmit={(e) => { e.preventDefault(); calculate() }}>
          {position ? (
            <div className="notice" style={{ margin: 0 }}><span>Sales de tu ubicación actual.</span>
              <button type="button" className="btn plain tiny" onClick={() => setPosition(null)}>Elegir una ciudad</button></div>
          ) : (
            <>
              <CitySelect value={car.city} onChange={(e) => setCar({ ...car, city: e.target.value })} />
              <button type="button" className="btn plain" onClick={useMyPosition} disabled={geo.busy}>{geo.busy ? 'Buscando tu ubicación…' : 'Usar mi ubicación'}</button>
              <ErrorNotice error={geo.error} />
              <p className="small muted">Tu ubicación se envía al servicio de rutas (OSRM) para este cálculo. No la guardamos.</p>
            </>
          )}
          <Select label="Vas a" value={resort ?? ''} onChange={(e) => setChosen(e.target.value)} options={options} />
          <FuelSelect value={car.fuel} onChange={(e) => setCar({ ...car, fuel: e.target.value })} />
          <button className="btn" disabled={state.busy || !resort}>{state.busy ? 'Calculando…' : 'Calcular ruta'}</button>
          {changed && <button type="button" className="link small" style={{ justifySelf: 'start' }} onClick={saveCar}>Guardar ciudad y coche en mi cuenta</button>}
        </form>
        <div aria-live="polite">
          <ErrorNotice error={state.error} />
          {state.data ? <Result key={turn.current} data={state.data} from={state.from} />
            : !state.busy && !state.error && <p className="muted">Rellena los datos y pulsa «Calcular ruta».</p>}
        </div>
      </div>
    </div>
  )
}

function Result({ data, from }) {
  const has = useSources()
  const { route, stop, origin, resort, arrival } = data
  const electric = isElectric(data.fuel)
  const known = has(stopSource(data.fuel))
  const [picked, setPicked] = useState(0)
  const option = stop.options[picked]
  const stations = data.stations ?? []
  const [seen, setSeen] = useState(null) // la parada que se ha pulsado en el mapa
  const cheapest = !electric && stations.length ? Math.min(...stations.map((s) => s.price)) : null
  const good = (s) => (electric ? s.max_kw >= FAST_KW : s.price === cheapest)
  const label = (s) => (electric ? kw(s.max_kw) : litre(s.price))
  const pick = (id) => {
    const i = stop.options.findIndex((o) => o.id === id)
    if (i >= 0) { setPicked(i); setSeen(null) } else setSeen(id)
  }
  // El camino pasando por la parada elegida. Mientras llega, se ve la ruta directa.
  const [lines, setLines] = useState({})
  useEffect(() => {
    if (!option || lines[option.id] || route.estimated) return
    api('/analytics/route/line', { method: 'POST', body: { resort_id: resort.id, ...from, via: { lat: option.lat, lon: option.lon } } })
      .then((r) => !r.estimated && setLines((all) => ({ ...all, [option.id]: r.points })), () => {})
  }, [option?.id]) // eslint-disable-line
  const line = route.estimated && option ? [route.points[0], [option.lat, option.lon], route.points.at(-1)] : lines[option?.id] ?? route.points
  return (
    <>
      <dl className="facts" style={{ marginTop: 0 }}>
        <div><dt>Distancia</dt><dd>{num(route.km)} km<small>de ida{route.estimated && ', aprox.'}</small></dd></div>
        <div><dt>Tiempo</dt><dd>{duration(route.minutes)}<small>en coche, sin paradas</small></dd></div>
      </dl>
      {has('trafico') && <OnTheWay traffic={data.traffic} />}
      {known && <Stop stop={stop} picked={picked} setPicked={setPicked} electric={electric} cheapest={cheapest} />}
      <Map label={`Ruta de ${origin.name} a ${resort.name}`} line={line} dashed={route.estimated} view={route.points}
        markers={[
          { id: 'start', lat: origin.lat, lon: origin.lon, kind: 'start', text: origin.name },
          (has('pistas') ? resortMarker : placeMarker)(arrival),
          ...(has('trafico') ? data.traffic.items.filter((i) => i.important).map((i) => trafficMarker(i)) : []),
          // Todas las del camino, en pequeño; la parada elegida, con su precio o su potencia.
          ...stations.filter((s) => s.id !== option?.id).map((s) => ({
            id: s.id, lat: s.lat, lon: s.lon, kind: `fuel${good(s) ? ' cheap' : ''}`, selected: s.id === seen,
            title: electric ? `${s.town}, ${s.operator ?? 'cargador'}: ${kw(s.max_kw)}` : `${s.town}, ${s.brand}: ${litre(s.price)}`,
            onClick: () => pick(s.id) })),
          ...(option ? [{ id: option.id, lat: option.lat, lon: option.lon, kind: 'price', selected: true, text: `${option.town} ${label(option)}` }] : []),
        ]} />
      {stations.length > 0 && <Stations stations={stations} stop={option} seen={seen} electric={electric} good={good} label={label} onPick={pick} />}
      <p className="small muted" style={{ marginTop: '0.5rem' }}>{route.estimated
        ? 'Ahora no podemos calcular la ruta por carretera: la línea es recta y los kilómetros, aproximados.'
        : has('trafico')
          ? 'Ruta por carretera de OSRM, con datos de OpenStreetMap. No se desvía por los cortes: mira los avisos de tráfico.'
          : 'Ruta por carretera de OSRM, con datos de OpenStreetMap. No tiene en cuenta el tráfico, los puertos cerrados ni si hacen falta cadenas.'}</p>
      {known && data.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
      <div className="card" style={{ marginTop: '1.2rem' }}>
        <h3>Al llegar a {resort.name}</h3>
        {has('pistas') && <p><Light item={arrival} /></p>}
        <p>{has('pistas') && (arrival.slopes?.slopes_open == null ? 'Pistas: sin dato. ' : `${arrival.slopes.slopes_open} de ${arrival.slopes.slopes_total} pistas abiertas. `)}Nieve: {num(arrival.weather?.snow_depth_cm, ' cm')}.{has('afluencia') && ` Gente: ${CROWD[arrival.crowd_level]?.toLowerCase() ?? 'sin dato'}.`}</p>
        {!has('pistas') && <p className="small muted">No sabemos si está abierta: míralo en su web antes de salir.</p>}
      </div>
      <p className="actions" style={{ marginTop: '1.2rem' }}>
        <a className="btn" target="_blank" rel="noreferrer" href={directions(resort, option)}>Abrir en Google Maps</a>
        <Link className="btn plain" to={`/estacion/${resort.id}`}>Ver estación</Link>
      </p>
      <Freshness sources={data.sources.slice(0, 2)} />
    </>
  )
}

/** Avisos de trafico a menos de 1 km de la ruta, en el orden en que te los encuentras. */
function OnTheWay({ traffic }) {
  const hot = traffic.items.filter((i) => i.important)
  return (
    <section className={`on-way${hot.length ? ' warn' : ''}`} aria-label="Tráfico en tu ruta">
      <h2>{!traffic.checked ? 'Tráfico en tu ruta' : hot.length ? `${hot.length === 1 ? 'Un aviso' : `${hot.length} avisos`} en tu ruta` : 'Sin cortes ni nieve en tu ruta'}</h2>
      <Incidents important={hot} others={traffic.items.filter((i) => !i.important)} where={(i) => `km ${num(i.route_km)} de tu ruta`}
        calm={traffic.checked ? 'No hay carreteras cortadas ni avisos de nieve a menos de 1 km de tu camino.' : 'No hemos podido revisar el camino.'} />
      {traffic.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
      <TrafficFreshness sources={traffic.sources} />
    </section>
  )
}

// El punto de salida no se pone en el enlace: lo pide Google Maps al abrirse.
const directions = (resort, stop) => `https://www.google.com/maps/dir/?${new URLSearchParams({
  api: 1, travelmode: 'driving', destination: resort.access.join(','), ...(stop && { waypoints: `${stop.lat},${stop.lon}` }) })}`

const detour = (o) => (o.detour_km < 2 ? 'Te pilla de paso' : `Te desvías unos ${num(o.detour_km)} km entre ida y vuelta`)

function Stop({ stop, picked, setPicked, electric, cheapest }) {
  if (stop.status === 'no_station') {
    return (
      <section className="refuel warn">
        <h2>{electric ? 'No hay puntos de recarga en tu camino' : 'No hay gasolineras con precio en tu camino'}</h2>
        <p>No hemos encontrado ninguno a menos de 5 km de la ruta. {electric ? 'Sal con la batería cargada.' : 'Reposta antes de salir.'}</p>
      </section>
    )
  }
  const o = stop.options[picked]
  return (
    <section className="refuel" aria-label={electric ? 'Dónde cargar' : 'Dónde repostar'}>
      <h2>{electric ? `Carga en ${o.town}` : `Reposta en ${o.town}`}{picked > 0 && ' (otra opción)'}</h2>
      {electric ? (
        <>
          <p><strong>{kw(o.max_kw)}</strong>{o.max_kw >= FAST_KW ? ', carga rápida' : ''}, en {o.name ?? 'un punto de recarga'}{o.operator && ` (${o.operator})`}, km {num(o.km)} de tu ruta.</p>
          <p className="small muted">{detour(o)}. {o.points === 1 ? 'Un punto' : `${num(o.points)} puntos`}{o.connectors?.length > 0 && `: ${o.connectors.join(', ')}`}.{o.hours && ` Horario: ${o.hours}.`}
            {picked === 0 && !(o.max_kw >= FAST_KW) && ' No hay ninguno rápido en el camino: este es el más potente.'}</p>
        </>
      ) : (
        <>
          <p><strong>{litre(o.price)}</strong> en {o.brand}, km {num(o.km)} de tu ruta.</p>
          <p className="small muted">{detour(o)}.{picked > 0 ? '' : o.price === cheapest ? ' Es la más barata del camino.' : o.detour_km < 5 ? ' Es la más barata de las que te pillan cerca.' : ' Todas te desvían: esta es la que menos.'}</p>
        </>
      )}
      {picked > 0 && <p className="small"><button type="button" className="link" onClick={() => setPicked(0)}>Volver a la recomendada</button></p>}
    </section>
  )
}

/** Todas las paradas del camino, por km, plegadas: se abren si se quiere mirar. */
function Stations({ stations, stop, seen, electric, good, label, onPick }) {
  const marked = stations.find((s) => s.id === seen)
  return (
    <>
      {marked && <p className="small" style={{ marginTop: '0.5rem' }}><strong>{marked.town}</strong>, {electric ? marked.operator ?? 'cargador' : marked.brand}: {label(marked)}, km {num(marked.km)} de tu ruta{marked.detour_km >= 2 && `, ${num(marked.detour_km)} km de desvío`}.</p>}
      <details className="more fuel-list">
        <summary>{electric ? `Los ${num(stations.length)} puntos de recarga de tu ruta` : `Las ${num(stations.length)} gasolineras de tu ruta`}</summary>
        <div className="scroll list-scroll"><table className="small">
          <thead><tr><th className="r">Km</th><th>Dónde</th><th className="r">{electric ? 'Potencia' : 'Precio'}</th><th className="r">Desvío</th></tr></thead>
          <tbody>{stations.map((s) => (
            <tr key={s.id} className={s.id === stop?.id ? 'here' : undefined}>
              <td className="r">{num(s.km)}</td>
              <td><button type="button" className="link" onClick={() => onPick(s.id)}>{s.town}</button> <span className="muted">{electric ? s.operator : s.brand}</span>
                {s.id === stop?.id && ' · parada'}{good(s) && (electric ? ' · rápida' : ' · la más barata')}</td>
              <td className="r">{label(s)}</td><td className="r">{s.detour_km < 2 ? 'de paso' : `${num(s.detour_km)} km`}</td>
            </tr>
          ))}</tbody>
        </table></div>
      </details>
    </>
  )
}
