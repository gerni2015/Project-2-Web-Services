import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { CitySelect, FuelSelect, isElectric, stopSource, useCar } from '../components/car.jsx'
import { PriceChart } from '../components/charts.jsx'
import Map from '../components/Map.jsx'
import { Freshness, Load, Select } from '../components/ui.jsx'
import { FAST_KW, FUELS, day, kw, litre, num } from '../format.js'
import { resortOptions, useApi, useFavorites, useSources, useTitle } from '../hooks.jsx'

const SORTS = {
  fuel: { price: ['Precio', (a, b) => a.price - b.price], km: ['Orden en la ruta', (a, b) => a.km - b.km], detour: ['Menos desvío', (a, b) => a.detour_km - b.detour_km] },
  electric: { power: ['Potencia', (a, b) => (b.max_kw ?? 0) - (a.max_kw ?? 0)], km: ['Orden en la ruta', (a, b) => a.km - b.km], detour: ['Menos desvío', (a, b) => a.detour_km - b.detour_km] },
}

export default function Fuel() {
  const overview = useOutletContext()
  const favorites = useFavorites()
  const options = resortOptions(overview.data, favorites)
  const [car, setCar] = useCar()
  const [chosen, setChosen] = useState('')
  const [sort, setSort] = useState('')
  const resort = chosen || options[0]?.[0]
  const electric = isElectric(car.fuel)
  const ready = useSources()(stopSource(car.fuel))
  const state = useApi(ready && resort && `/analytics/fuel/on-the-way?resort_id=${resort}&origin=${car.city}&fuel=${car.fuel}`)
  const title = electric ? 'Puntos de recarga' : 'Carburantes'
  useTitle(title)
  const set = (key) => (event) => { setCar({ ...car, [key]: event.target.value }); if (key === 'fuel') setSort('') }

  return (
    <div className="page page-top">
      <h1>{title}</h1>
      <div className="filters">
        <CitySelect value={car.city} onChange={set('city')} />
        <Select label="Vas a" value={resort ?? ''} onChange={(e) => setChosen(e.target.value)} options={options} />
        <FuelSelect value={car.fuel} onChange={set('fuel')} />
      </div>
      {overview.data && !ready ? <p className="notice">{electric ? 'Todavía no tenemos los puntos de recarga.' : 'Todavía no tenemos precios de carburante.'}</p>
        : <Load state={state}>{(data) => <OnTheWay data={data} sort={sort} setSort={setSort} />}</Load>}
    </div>
  )
}

function OnTheWay({ data, sort, setSort }) {
  const electric = isElectric(data.fuel)
  const sorts = SORTS[electric ? 'electric' : 'fuel']
  const order = sorts[sort] ? sort : Object.keys(sorts)[0]
  const best = data.stations.find((s) => s.id === (electric ? data.recommended : data.cheapest))
  const { origin, resort: to } = data
  if (!best) {
    return <p className="notice">{electric ? 'No hay puntos de recarga en este camino.' : `No hay gasolineras con precio de ${FUELS[data.fuel].toLowerCase()} en este camino.`}</p>
  }
  const rows = [...data.stations].sort(sorts[order][1])
  return (
    <>
      {electric ? (
        <>
          <p className="price" style={{ marginTop: '1.5rem' }}>{kw(best.max_kw)} en {best.town}</p>
          <p>{best.max_kw >= FAST_KW ? 'Es la carga rápida que menos te desvía' : 'No hay cargas rápidas: es el punto más potente'} entre {origin.name} y {to.name}{best.operator && `, de ${best.operator}`}.</p>
          <p className="small muted">{data.stations.length} puntos de recarga a menos de 5 km del camino. No damos precios: la fuente no los publica. {data.route.estimated && 'Ahora no podemos calcular la ruta: el camino es aproximado, en línea recta. '}{data.notes.join(' ')}</p>
        </>
      ) : (
        <>
          <p className="price" style={{ marginTop: '1.5rem' }}>{litre(best.price)} en {best.town}</p>
          <p>Es la más barata entre {origin.name} y {to.name}. La media del camino es de {litre(data.avg_price)}.</p>
          <p className="small muted">{data.route.estimated && 'Ahora no podemos calcular la ruta: el camino es aproximado, en línea recta. '}{data.notes.join(' ')}</p>
        </>
      )}
      <div className="mapview" style={{ marginTop: '1.2rem' }}>
        <Map label={`${electric ? 'Puntos de recarga' : 'Gasolineras'} entre ${origin.name} y ${to.name}`} line={data.route.points} dashed={data.route.estimated}
          view={data.route.points}
          markers={[
            { id: 'start', lat: origin.lat, lon: origin.lon, kind: 'start', text: origin.name },
            { id: 'end', lat: to.lat, lon: to.lon, kind: 'start', text: to.short },
            ...data.stations.map((s) => ({ id: s.id, lat: s.lat, lon: s.lon, kind: 'price', selected: s === best,
              text: electric ? kw(s.max_kw) : litre(s.price).replace(' €/l', '') })),
          ]} />
        <aside>
          <Select label="Ordenar por" value={order} onChange={(e) => setSort(e.target.value)} options={Object.entries(sorts).map(([k, [t]]) => [k, t])} />
          <div className="list-scroll"><table><tbody>{rows.map((s) => (
            <tr key={s.id}>
              {electric ? (
                <td><strong>{s.town}</strong>{s === best && ' (la recomendada)'}
                  <div className="small muted">{s.operator ?? 'Operador sin dato'}. {s.connectors.join(', ') || 'Conectores sin dato'}. Km {num(s.km)}, {s.detour_km < 2 ? 'sin desvío' : `${num(s.detour_km)} km de desvío`}</div></td>
              ) : (
                <td><strong>{s.town}</strong>{s === best && ' (la más barata)'}<div className="small muted">{s.brand}. Km {num(s.km)}, {s.detour_km < 2 ? 'sin desvío' : `${num(s.detour_km)} km de desvío`}</div></td>
              )}
              <td className="r"><strong>{electric ? kw(s.max_kw) : litre(s.price)}</strong></td>
            </tr>
          ))}</tbody></table></div>
          {!electric && <p className="small muted">Precios del {day(data.price_date)}.</p>}
        </aside>
      </div>
      <p style={{ marginTop: '1.2rem' }}><Link className="btn" to={`/ruta?estacion=${to.id}`}>{electric ? 'Decirme dónde cargar' : 'Decirme dónde repostar'}</Link></p>
      <Freshness sources={data.sources} />
      {!electric && (
        <section>
          <h2>Cómo ha ido el precio</h2>
          <p>{FUELS[data.fuel]} en las gasolineras de este camino, últimos 30 días.</p>
          <PriceChart history={data.history} />
        </section>
      )}
    </>
  )
}
