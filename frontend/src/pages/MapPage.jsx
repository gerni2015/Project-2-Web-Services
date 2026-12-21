import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { FuelSelect, isElectric, stopSource, useCar } from '../components/car.jsx'
import Map, { placeMarker, resortMarker } from '../components/Map.jsx'
import { Incident, TrafficFreshness, trafficMarker } from '../components/traffic.jsx'
import { ErrorNotice, Light, LightIcon, Load, Segmented, Select } from '../components/ui.jsx'
import { CROWD, FAST_KW, REGIONS, kw, litre, num } from '../format.js'
import { useApi, useAuth, useFavorites, useSources, useTitle } from '../hooks.jsx'

export default function MapPage() {
  const overview = useOutletContext()
  const { user } = useAuth()
  const favorites = useFavorites()
  const [car] = useCar()
  const has = useSources()
  const slopes = has('pistas')
  const [filter, setFilter] = useState({ region: '', open: false, mine: false, snow: '0' })
  const [gas, setGas] = useState(false)
  const [roads, setRoads] = useState(false)
  const [fuel, setFuel] = useState(car.fuel)
  const [picked, setPicked] = useState(null)
  const electric = isElectric(fuel)
  const stations = useApi(!gas ? null : electric ? '/analytics/chargers' : `/analytics/fuel/stations?fuel=${fuel}`)
  const traffic = useApi(roads ? '/analytics/traffic' : null)
  useTitle('Mapa')
  if (!overview.data) return <div className="page page-top"><Load state={overview} /></div>

  const all = overview.data.items
  const set = (key, value) => setFilter({ ...filter, [key]: value })
  const shown = all.filter((i) => (!filter.region || i.resort.region === filter.region)
    && (!filter.open || i.slopes?.is_open) && (!filter.mine || favorites.has(i.resort.id))
    && (filter.snow === '0' || (i.weather?.snow_depth_cm ?? -1) >= Number(filter.snow)))
  const prices = gas ? stations.data?.items ?? [] : []
  const resort = shown.find((i) => i.resort.id === picked)
  const station = prices.find((s) => s.id === picked)
  const incidents = roads ? traffic.data?.items ?? [] : []
  const incident = incidents.find((i) => i.id === picked)
  const zone = all.filter((i) => !filter.region || i.resort.region === filter.region)

  const markers = [
    ...shown.map((i) => (slopes ? resortMarker : placeMarker)(i, {
      ...(!slopes && { kind: 'price', text: num(i.weather?.snow_depth_cm, ' cm') }), selected: i === resort, title: `${i.resort.name}, ver datos`, onClick: () => setPicked(i.resort.id) })),
    // Precio escrito en las 60 mas baratas; el resto, un punto, para que el mapa se entienda.
    ...incidents.map((i) => trafficMarker(i, { selected: i === incident, onClick: () => setPicked(i.id) })),
    // Con electrico, la potencia escrita en los 60 mas potentes; el resto, un punto.
    ...prices.map((s, n) => ({
      id: s.id, lat: s.lat, lon: s.lon, kind: n < 60 ? 'price' : 'dot',
      text: n < 60 ? (electric ? kw(s.max_kw) : litre(s.price).replace(' €/l', '')) : '', selected: s === station,
      title: electric ? `Punto de recarga en ${s.town}, ${kw(s.max_kw)}` : `Gasolinera en ${s.town}, ${litre(s.price)}`,
      onClick: () => setPicked(s.id) })),
  ]

  return (
    <div className="page page-top">
      <h1>Mapa</h1>
      <div className="filters">
        <Segmented legend="Zona" name="region" value={filter.region} onChange={(v) => set('region', v)} options={[['', 'Todas'], ...Object.entries(REGIONS)]} />
        <Select label={<span className="sr">Nieve mínima</span>} value={filter.snow} onChange={(e) => set('snow', e.target.value)}
          options={[['0', 'Cualquier nieve'], ['30', 'Al menos 30 cm'], ['50', 'Al menos 50 cm'], ['80', 'Al menos 80 cm']]} />
        {slopes && <Check checked={filter.open} onChange={(v) => set('open', v)}>Solo abiertas</Check>}
        {user && <Check checked={filter.mine} onChange={(v) => set('mine', v)}>Solo mis favoritas</Check>}
        {(has('carburantes') || has('recarga')) && <Check checked={gas} onChange={setGas}>Ver gasolineras o cargadores</Check>}
        {has('trafico') && <Check checked={roads} onChange={setRoads}>Ver tráfico</Check>}
        {gas && <FuelSelect label={<span className="sr">Combustible</span>} value={fuel} onChange={(e) => setFuel(e.target.value)} />}
      </div>
      {gas && <ErrorNotice error={stations.error} retry={stations.reload} />}
      {gas && stations.data?.total === 0 && <p className="notice">{electric ? 'No hay puntos de recarga guardados.' : 'No hay precios de carburante guardados.'}</p>}
      {gas && !has(stopSource(fuel)) && <p className="notice">{electric ? 'Todavía no tenemos los puntos de recarga.' : 'Todavía no tenemos precios de carburante.'}</p>}
      {roads && <ErrorNotice error={traffic.error} retry={traffic.reload} />}
      <div className="mapview">
        <Map big label="Mapa de estaciones de esquí" markers={markers} view={zone.map((i) => [i.resort.lat, i.resort.lon])} />
        <aside>
          <div aria-live="polite">
            {resort && <ResortCard item={resort} has={has} />}
            {station && (
              <div className="card">
                <h2>{station.town}</h2>
                {electric ? <>
                  <p>{station.name}{station.operator && `, de ${station.operator}`}</p>
                  <p className="price">{kw(station.max_kw)}</p>
                  <p className="small">{station.max_kw >= FAST_KW ? 'Carga rápida. ' : ''}{station.points === 1 ? 'Un punto' : `${num(station.points)} puntos`}{station.connectors.length > 0 && `: ${station.connectors.join(', ')}`}.{station.hours && ` Horario: ${station.hours}.`}</p>
                  {station.address && <p className="small muted">{station.address}</p>}
                  <Link to="/carburantes">Ver los cargadores de tu ruta</Link>
                </> : <>
                  <p>{station.brand}</p>
                  <p className="price">{litre(station.price)}</p>
                  <Link to="/carburantes">Ver precios de tu ruta</Link>
                </>}
              </div>
            )}
            {incident && <div className="card"><ul className="incidents"><Incident item={incident} /></ul></div>}
            {!resort && !station && !incident && <p className="muted hint">Pulsa una estación para ver cómo está hoy.</p>}
          </div>
          {shown.length === 0 ? <p className="notice">Ninguna estación cumple estos filtros.</p> : (
            <ul className="picks">{shown.map((i) => (
              <li key={i.resort.id}><button type="button" aria-pressed={i === resort} onClick={() => setPicked(i.resort.id)}>
                {slopes && <LightIcon color={i.light.color} />}<span>{i.resort.name}</span>
                <span className="num muted">{slopes ? num(i.slopes?.slopes_open_pct, ' %') : num(i.weather?.snow_depth_cm, ' cm')}</span>
              </button></li>
            ))}</ul>
          )}
          {roads && traffic.data && <>
            <p className="small muted">{traffic.data.total} incidencias de tráfico: con «!», carreteras cortadas o nieve. {traffic.data.notes.join(' ')}</p>
            <TrafficFreshness sources={traffic.data.sources} />
          </>}
          <p className="small muted">{slopes ? 'El porcentaje es la parte de pistas abiertas, según LiftRadar.' : 'Los centímetros son el espesor de nieve a media altura, según Open-Meteo.'}</p>
        </aside>
      </div>
    </div>
  )
}

const Check = ({ checked, onChange, children }) => (
  <label className="check"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />{children}</label>
)

const ResortCard = ({ item, has }) => (
  <div className="card">
    <h2>{item.resort.name}</h2>
    {has('pistas') && <p><Light item={item} /></p>}
    {has('pistas') && <p>{item.slopes?.slopes_open == null ? 'Pistas: sin dato' : `${item.slopes.slopes_open} de ${item.slopes.slopes_total} pistas abiertas`}</p>}
    <p>Nieve: {num(item.weather?.snow_depth_cm, ' cm')}.{has('afluencia') && ` Gente: ${CROWD[item.crowd_level]?.toLowerCase() ?? 'sin dato'}.`}</p>
    {item.weather && <p>De {num(item.weather.temp_min_c)} a {num(item.weather.temp_max_c)} °C, viento de {num(item.weather.wind_max_kmh, ' km/h')}.</p>}
    <p className="actions">
      <Link className="btn tiny" to={`/estacion/${item.resort.id}`}>Ver estación</Link>
      <Link className="btn plain tiny" to={`/ruta?estacion=${item.resort.id}`}>Cómo llegar</Link>
    </p>
  </div>
)
