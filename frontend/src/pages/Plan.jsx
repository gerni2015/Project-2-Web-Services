import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CarFields, CitySelect, carProblem, useCar } from '../components/car.jsx'
import { Bar, Load, Segmented } from '../components/ui.jsx'
import { EXPECTED, dec, eur, isoDay, longDay, num } from '../format.js'
import { useApi, useSources, useTitle } from '../hooks.jsx'

const PRIORITIES = [['balanced', 'Un poco de todo'], ['snow', 'Mucha nieve'], ['calm', 'Poca gente'], ['price', 'Gastar poco']]
const crowdText = (level) => EXPECTED[level < 1.6 ? 'low' : level < 2.4 ? 'medium' : 'high']

function dates(when) {
  if (when === 'weekend') {
    const today = new Date().getDay() // 0 es domingo
    return today === 0 ? [isoDay(), isoDay()] : [isoDay(6 - today), isoDay(7 - today)]
  }
  return [isoDay(), isoDay(when - 1)]
}

export default function Plan() {
  const [car, setCar] = useCar()
  const [when, setWhen] = useState('weekend')
  const [priority, setPriority] = useState('balanced')
  const has = useSources()
  const options = PRIORITIES.filter(([key]) => key !== 'calm' || has('afluencia'))
    .map(([key, text]) => [key, key === 'price' && !has('carburantes') ? 'Ir cerca' : text])
  const [from, to] = dates(when)
  const query = new URLSearchParams({ origin: car.city, from, to, priority, fuel: car.fuel, consumption: car.consumption, people: car.people })
  const state = useApi(carProblem(car) ? null : `/analytics/plan?${query}`)
  useTitle('Planificar')
  return (
    <div className="page page-top">
      <h1>¿A dónde vamos a esquiar?</h1>
      <div className="split">
        <div className="form">
          <Segmented legend="Cuándo" name="when" value={when} onChange={setWhen} options={[['weekend', 'Este finde'], ['3', '3 días'], ['7', '7 días']]} />
          <div>
            <p style={{ fontWeight: 600, fontSize: '0.9rem', marginBottom: '0.3rem' }}>Lo que más te importa</p>
            <Segmented legend="Lo que más te importa" name="priority" value={priority} onChange={setPriority} options={options} />
          </div>
          <CitySelect value={car.city} onChange={(e) => setCar({ ...car, city: e.target.value })} />
          {has('carburantes') && <CarFields car={car} onChange={setCar} tank={false} />}
        </div>
        <div><Load state={state}>{(data) => <Results data={data} />}</Load></div>
      </div>
    </div>
  )
}

function Results({ data }) {
  const has = useSources()
  const near = data.price_from === 'distance'
  const parts = {
    snow: data.open_known ? 'Nieve y pistas' : 'Nieve', wind: 'Poco viento',
    crowd: has('afluencia') ? 'Poca gente' : 'Día laborable', price: near ? 'Cerca' : 'Viaje barato' }
  const [best, rest] = [data.items.slice(0, 3), data.items.slice(3)]
  return (
    <>
      {!data.open_known && <p className="notice">No sabemos qué estaciones están abiertas: esto solo mira la nieve, el viento y la distancia. Comprueba en la web de la estación que abre.</p>}
      {best.length === 0 && <p className="notice">No hay ninguna estación {data.open_known && 'abierta '}con previsión para esos días.</p>}
      <ol className="options">{best.map((i, n) => (
        <li key={i.resort.id} className="card">
          <div className="row">
            <h2>{n + 1}. {i.resort.name}</h2>
            <p className="score"><strong>{i.score}</strong> de 100</p>
          </div>
          <p className="when">{longDay(i.date)}</p>
          <p>{reasons(i, has('afluencia'))}</p>
          <div className="points">{Object.entries(parts).map(([key, label]) => (
            <div key={key} className="small">{label}{i.parts[key] == null && ': sin dato'}<Bar value={i.parts[key]} /></div>
          ))}</div>
          <p className="actions">
            <Link className="btn tiny" to={`/ruta?estacion=${i.resort.id}`}>Ver la ruta</Link>
            <Link className="btn plain tiny" to={`/estacion/${i.resort.id}`}>Ver estación</Link>
          </p>
        </li>
      ))}</ol>
      {rest.length + data.excluded.length > 0 && (
        <details>
          <summary>Ver las demás estaciones</summary>
          <table><tbody>
            {rest.map((i) => (
              <tr key={i.resort.id}><td><Link to={`/estacion/${i.resort.id}`}>{i.resort.name}</Link><div className="small muted">{longDay(i.date)}</div></td><td className="r">{i.score} de 100</td></tr>
            ))}
            {data.excluded.map((i) => (
              <tr key={i.resort.id}><td><Link to={`/estacion/${i.resort.id}`}>{i.resort.name}</Link></td><td className="r muted">{i.reason}</td></tr>
            ))}
          </tbody></table>
        </details>
      )}
      <p className="small muted" style={{ marginTop: '1rem' }}>
        {has('afluencia') ? 'La gente se calcula con lo habitual en cada estación y con los festivos.' : 'Fines de semana y festivos puntúan menos, porque suele haber más gente.'}{data.open_known && ' Las pistas abiertas son las de hoy, según LiftRadar.'}{!near && ' El gasto es solo de combustible, sin peajes.'} Nieve y tiempo: Open-Meteo.{data.items.some((i) => i.trip.estimated) && ' Las distancias son aproximadas.'}
      </p>
    </>
  )
}

function reasons(i, crowds) {
  const list = [
    i.weather.snow_depth_cm != null && `${num(i.weather.snow_depth_cm)} cm de nieve`,
    i.fresh_48h_cm >= 1 && `${dec(i.fresh_48h_cm)} cm nuevos`,
    i.slopes_open_pct != null && `${num(i.slopes_open_pct)} % de pistas abiertas hoy`,
    i.weather.wind_max_kmh != null && `viento de ${num(i.weather.wind_max_kmh)} km/h`,
    crowds && crowdText(i.crowd_level).toLowerCase(),
    i.trip.per_person_eur == null && `a ${num(i.trip.km)} km`,
    i.trip.per_person_eur != null && `${eur(i.trip.per_person_eur)} de gasolina por persona`,
  ].filter(Boolean)
  return `${list.join(', ')}.`
}
