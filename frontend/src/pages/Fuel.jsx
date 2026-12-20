import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { CarFields, CitySelect, FuelSelect, carProblem, useCar } from '../components/car.jsx'
import { PriceChart } from '../components/charts.jsx'
import Map from '../components/Map.jsx'
import { Freshness, Load, Segmented, Select } from '../components/ui.jsx'
import { FUELS, day, eur, litre, num } from '../format.js'
import { resortOptions, useApi, useFavorites, useSources, useTitle } from '../hooks.jsx'

const SORTS = { price: ['Precio', (a, b) => a.price - b.price], km: ['Orden en la ruta', (a, b) => a.km - b.km], detour: ['Menos desvío', (a, b) => a.detour_km - b.detour_km] }

export default function Fuel() {
  const overview = useOutletContext()
  const favorites = useFavorites()
  const options = resortOptions(overview.data, favorites)
  const [car, setCar] = useCar()
  const [chosen, setChosen] = useState('')
  const [sort, setSort] = useState('price')
  const resort = chosen || options[0]?.[0]
  const ready = useSources()('carburantes')
  const state = useApi(ready && resort && `/analytics/fuel/on-the-way?resort_id=${resort}&origin=${car.city}&fuel=${car.fuel}`)
  useTitle('Carburantes')
  const set = (key) => (event) => setCar({ ...car, [key]: event.target.value })
  if (overview.data && !ready) {
    return <div className="page page-top"><h1>Carburantes</h1><p className="notice">Todavía no tenemos precios de carburante.</p></div>
  }

  return (
    <div className="page page-top">
      <h1>Carburantes</h1>
      <div className="filters">
        <CitySelect value={car.city} onChange={set('city')} />
        <Select label="Vas a" value={resort ?? ''} onChange={(e) => setChosen(e.target.value)} options={options} />
        <FuelSelect value={car.fuel} onChange={set('fuel')} />
      </div>
      <Load state={state}>{(data) => {
        const best = data.stations.find((s) => s.id === data.cheapest)
        if (!best) return <p className="notice">No hay gasolineras con precio de {FUELS[data.fuel].toLowerCase()} en este camino.</p>
        const rows = [...data.stations].sort(SORTS[sort][1])
        const { origin, resort: to } = data
        return (
          <>
            <p className="price" style={{ marginTop: '1.5rem' }}>{litre(best.price)} en {best.town}</p>
            <p>Es la más barata entre {origin.name} y {to.name}: {eur((data.avg_price - best.price) * 50)} menos que la media al llenar 50 litros.</p>
            <p className="small muted">La media del camino es de {litre(data.avg_price)}. {data.route.estimated && 'Ahora no podemos calcular la ruta: el camino es aproximado, en línea recta. '}{data.notes.join(' ')}</p>
            <div className="mapview" style={{ marginTop: '1.2rem' }}>
              <Map label={`Gasolineras entre ${origin.name} y ${to.name}`} line={data.route.points} dashed={data.route.estimated}
                view={data.route.points}
                markers={[
                  { id: 'start', lat: origin.lat, lon: origin.lon, kind: 'start', text: origin.name },
                  { id: 'end', lat: to.lat, lon: to.lon, kind: 'start', text: to.short },
                  ...data.stations.map((s) => ({ id: s.id, lat: s.lat, lon: s.lon, kind: 'price', text: litre(s.price).replace(' €/l', ''), selected: s === best })),
                ]} />
              <aside>
                <Select label="Ordenar por" value={sort} onChange={(e) => setSort(e.target.value)} options={Object.entries(SORTS).map(([k, [t]]) => [k, t])} />
                <div className="list-scroll"><table><tbody>{rows.map((s) => (
                  <tr key={s.id}>
                    <td><strong>{s.town}</strong>{s === best && ' (la más barata)'}<div className="small muted">{s.brand}. Km {num(s.km)}, {s.detour_km < 2 ? 'sin desvío' : `${num(s.detour_km)} km de desvío`}</div></td>
                    <td className="r"><strong>{litre(s.price)}</strong></td>
                  </tr>
                ))}</tbody></table></div>
                <p className="small muted">Precios del {day(data.price_date)}.</p>
              </aside>
            </div>
            <p style={{ marginTop: '1.2rem' }}><Link className="btn" to={`/ruta?estacion=${to.id}`}>Decirme dónde repostar</Link></p>
            <Freshness sources={data.sources} />
            <section>
              <h2>Cómo ha ido el precio</h2>
              <p>{FUELS[data.fuel]} en las gasolineras de este camino, últimos 30 días.</p>
              <PriceChart history={data.history} />
            </section>
            <Calculator km={data.route.km} price={data.avg_price} car={car} setCar={setCar} />
          </>
        )
      }}</Load>
    </div>
  )
}

function Calculator({ km, price, car, setCar }) {
  const [both, setBoth] = useState('2')
  const litres = (km * both * car.consumption) / 100
  return (
    <section>
      <h2>Cuánto gastarás</h2>
      <div className="split">
        <div className="form">
          <Segmented legend="Trayecto" name="both" value={both} onChange={setBoth} options={[['1', 'Solo ida'], ['2', 'Ida y vuelta']]} />
          <CarFields car={car} onChange={setCar} tank={false} />
        </div>
        {!carProblem(car) && (
          <div>
            <p className="price">{eur((litres * price) / car.people)} por persona</p>
            <p>{eur(litres * price)} en total: {num(km * both)} km y {num(litres)} litros al precio medio del camino.</p>
            <p className="small muted">Sin peajes.</p>
          </div>
        )}
      </div>
    </section>
  )
}
