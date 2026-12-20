import { useEffect, useRef, useState } from 'react'
import { Link, useOutletContext, useSearchParams } from 'react-router-dom'
import { api } from '../api.js'
import { CarFields, CitySelect, carBody, carProblem, useCar } from '../components/car.jsx'
import Map, { placeMarker, resortMarker } from '../components/Map.jsx'
import { Incidents, TrafficFreshness, trafficMarker } from '../components/traffic.jsx'
import { ErrorNotice, Freshness, Light, Select } from '../components/ui.jsx'
import { CROWD, dec, duration, eur, litre, num } from '../format.js'
import { resortOptions, useAuth, useFavorites, useTitle, useSources } from '../hooks.jsx'

const LEVELS = [['5', 'En reserva'], ['25', 'Un cuarto'], ['50', 'La mitad'], ['75', 'Tres cuartos'], ['100', 'Lleno']]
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
  const [level, setLevel] = useState('50')
  const [position, setPosition] = useState(null)
  const [geo, setGeo] = useState({})
  const [state, setState] = useState({})
  const turn = useRef(0)
  const resort = chosen || options[0]?.[0]
  useTitle('Mi ruta')

  const calculate = async (from = position) => {
    if (carProblem(car)) return
    const mine = ++turn.current
    setState((s) => ({ ...s, busy: true, error: null }))
    const { city, ...rest } = carBody(car)
    try {
      const data = await api('/analytics/route', {
        method: 'POST', body: { resort_id: resort, level_pct: Number(level), ...rest, ...(from ? { position: from } : { city }) } })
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
  const changed = user && !carProblem(car) && JSON.stringify(carBody(car)) !== JSON.stringify(user.car && carBody(user.car))

  return (
    <div className="page page-top">
      <h1>Mi ruta</h1>
      <p className="prose">{has('carburantes') ? 'Te dice cuánto cuesta llegar y dónde te sale mejor parar a repostar.' : 'Te dice cuánto se tarda, por dónde se va y si te llega con lo que llevas en el depósito.'}</p>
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
          <Select label="Te queda en el depósito" value={level} onChange={(e) => setLevel(e.target.value)} options={LEVELS} />
          <CarFields car={car} onChange={setCar} />
          <button className="btn" disabled={state.busy || !resort || Boolean(carProblem(car))}>{state.busy ? 'Calculando…' : 'Calcular ruta'}</button>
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
  const prices = has('carburantes')
  const { route, stop, origin, resort, arrival } = data
  const [picked, setPicked] = useState(0)
  const option = stop.options[picked]
  const trip = option?.trip ?? data.trip
  // El camino pasando por la gasolinera elegida. Mientras llega, se ve la ruta directa.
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
        <div><dt>Distancia</dt><dd>{num(route.km)} km<small>{duration(route.minutes)} de ida{route.estimated && ', aprox.'}</small></dd></div>
        {prices ? <><div><dt>Gasto por persona</dt><dd>{eur(trip.per_person_eur)}<small>ida y vuelta</small></dd></div>
        <div><dt>Gasto total</dt><dd>{eur(trip.total_eur)}<small>{dec(data.litres)} litros, sin peajes</small></dd></div></>
          : <div><dt>Combustible</dt><dd>{dec(data.litres)} litros<small>ida y vuelta</small></dd></div>}
      </dl>
      {has('trafico') && <OnTheWay traffic={data.traffic} />}
      <Stop stop={stop} picked={picked} setPicked={setPicked} missing={data.missing.length > 0} prices={prices} />
      <Map label={`Ruta de ${origin.name} a ${resort.name}`} line={line} dashed={route.estimated} view={route.points}
        markers={[
          { id: 'start', lat: origin.lat, lon: origin.lon, kind: 'start', text: origin.name },
          (has('pistas') ? resortMarker : placeMarker)(arrival),
          ...(has('trafico') ? data.traffic.items.filter((i) => i.important).map((i) => trafficMarker(i)) : []),
          ...stop.options.map((o, i) => ({
            id: o.id, lat: o.lat, lon: o.lon, kind: 'price', text: `${o.town} ${litre(o.price)}`, selected: i === picked, onClick: () => setPicked(i) })),
        ]} />
      <p className="small muted" style={{ marginTop: '0.5rem' }}>{route.estimated
        ? 'Ahora no podemos calcular la ruta por carretera: la línea es recta y los kilómetros, aproximados.'
        : has('trafico')
          ? 'Ruta por carretera de OSRM, con datos de OpenStreetMap. No se desvía por los cortes: mira los avisos de tráfico.'
          : 'Ruta por carretera de OSRM, con datos de OpenStreetMap. No tiene en cuenta el tráfico, los puertos cerrados ni si hacen falta cadenas.'}</p>
      {prices && data.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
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

function Stop({ stop, picked, setPicked, missing, prices }) {
  if (stop.status === 'not_needed') {
    return <div className="stop"><h2>No hace falta que pares</h2><p>Con lo que llevas haces unos {num(stop.range_km)} km sin tocar la reserva: te llega para ir y volver.</p></div>
  }
  if (stop.status === 'no_station') {
    return (
      <div className="stop warn"><h2>{!prices ? 'Tendrás que repostar' : missing ? 'No tenemos precios en esta ruta' : 'No llegas a ninguna gasolinera de la ruta'}</h2>
        <p>Con lo que llevas haces unos {num(stop.range_km)} km sin tocar la reserva, y no te llega para ir y volver. Reposta antes de salir.</p></div>
    )
  }
  const o = stop.options[picked]
  return (
    <div className={`stop${stop.status === 'urgent' ? ' warn' : ''}`}>
      <h2>{stop.status === 'urgent' ? `Vas muy justo: para en ${o.town}` : `Reposta en ${o.town}`}</h2>
      <p className="price">{num(o.litres)} litros, {eur(o.pay_eur)}</p>
      <p>{o.brand}, hacia el km {num(o.km)}, a {litre(o.price)}. {o.detour_km < 2 ? 'Te pilla de paso' : `Te desvías unos ${num(o.detour_km)} km entre ida y vuelta`}.
        {o.saving_eur >= 0.5 && ` Ahorras ${eur(o.saving_eur)} frente a la media de la ruta.`}</p>
      <p>{o.covers_return ? 'Con eso vuelves a casa sin parar otra vez.' : 'No te llegará para la vuelta: tendrás que repostar otra vez.'}</p>
      {stop.options.length > 1 && (
        <ul className="picks">{stop.options.map((s, i) => (
          <li key={s.id}><button type="button" aria-pressed={i === picked} onClick={() => setPicked(i)}>
            <span><strong>{s.town}</strong>{i === 0 && ' (recomendada)'}<span className="small muted" style={{ display: 'block' }}>km {num(s.km)}, {num(s.detour_km)} km de desvío</span></span>
            <span className="num">{litre(s.price)}</span>
          </button></li>
        ))}</ul>
      )}
    </div>
  )
}
