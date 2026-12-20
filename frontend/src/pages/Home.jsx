import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import Range, { FULL_SNOW } from '../components/Range.jsx'
import { Bar, ErrorNotice, Light, LightIcon, Load, Segmented, Select } from '../components/ui.jsx'
import { CROWD, REGIONS, dec, eur, isoDay, longDay, num } from '../format.js'
import { useApi, useAuth, useFavorites, useSources, useTitle } from '../hooks.jsx'

const pct = (i) => i.slopes?.slopes_open_pct ?? -1
const snow = (i) => i.weather?.snow_depth_cm ?? -1
// texto, orden y fuente que necesita
const SORTS = {
  slopes: ['Más pistas abiertas', (a, b) => pct(b) - pct(a), 'pistas'],
  snow: ['Más nieve', (a, b) => snow(b) - snow(a)],
  crowd: ['Menos gente', (a, b) => (a.crowd_level ?? 9) - (b.crowd_level ?? 9) || pct(b) - pct(a), 'afluencia'],
  west: ['De oeste a este', (a, b) => a.resort.lon - b.resort.lon],
}
const capital = (text) => text[0].toUpperCase() + text.slice(1)

export default function Home() {
  const overview = useOutletContext()
  const { user } = useAuth()
  const favorites = useFavorites()
  const [region, setRegion] = useState('')
  const has = useSources()
  const slopes = has('pistas')
  const [chosen, setSort] = useState(null)
  const sort = chosen ?? (slopes ? 'slopes' : 'snow')
  const car = user?.car
  const trips = useApi(car && favorites.any && has('carburantes')
    ? `/analytics/plan?origin=${car.city}&fuel=${car.fuel}&consumption=${car.consumption}&people=${car.people}` : null)
  const alerts = useApi(favorites.any && has('trafico') ? '/analytics/traffic?important=true' : null)
  useTitle('Hoy')

  if (!overview.data) return <div className="page page-top"><Load state={overview} /></div>
  const items = overview.data.items
  const open = items.filter((i) => i.slopes?.is_open)
  const best = [...open].sort(SORTS.slopes[1])[0]
  const snowiest = [...items].sort(SORTS.snow[1])[0]
  const shown = items
    .filter((i) => !region || i.resort.region === region)
    .sort(SORTS[sort][1])

  const Title = favorites.any ? 'h2' : 'h1'
  const mine = items.filter((i) => favorites.has(i.resort.id)).sort(SORTS[slopes ? 'slopes' : 'snow'][1])

  return (
    <>
      <div className="range-hero">
        <header>
          <p>{capital(longDay(isoDay()))}</p>
          {mine.length > 0 && <Mine items={mine} trips={trips.data} alerts={alerts.data?.items} has={has} />}
          <Title>{!slopes ? 'Cuánta nieve hay hoy' : open.length ? `Hoy abren ${open.length} de ${items.length} estaciones` : 'Hoy no consta ninguna estación abierta'}</Title>
          {!slopes && snow(snowiest) > 0 && (
            <p>Donde más hay es en{' '}
              <Link to={`/estacion/${snowiest.resort.id}`} style={{ color: 'inherit', fontWeight: 650 }}>{snowiest.resort.name}</Link>:
              {' '}{num(snow(snowiest))} cm a media altura.</p>
          )}
          {best && (
            <p>La que tiene más parte abierta es{' '}
              <Link to={`/estacion/${best.resort.id}`} style={{ color: 'inherit', fontWeight: 650 }}>{best.resort.name}</Link>,
              con {best.slopes.slopes_open} de {best.slopes.slopes_total} pistas.</p>
          )}
          {user && mine.length === 0 && <p>Pulsa la estrella de tus estaciones y las verás aquí nada más entrar.</p>}
        </header>
        <Range items={items} bySnow={!slopes} isFavorite={favorites.has} />
      </div>
      <div className="page">
        <div className="legend" style={{ marginTop: '0.6rem' }}>
          {slopes ? <><span><LightIcon color="green" />Buen día</span><span><LightIcon color="yellow" />Con pegas</span>
          <span><LightIcon color="red" />Cerrada o mal día</span><span><LightIcon color="unknown" />No informa</span>
          <span className="muted">Cada baliza va de la cota más baja a la más alta y se llena según las pistas abiertas (datos de LiftRadar).</span></>
            : <span className="muted">Cada baliza se llena según la nieve que hay: llena son {FULL_SNOW} cm o más. No tenemos datos de qué estaciones están abiertas: míralo en su web antes de ir.</span>}
        </div>
        <section>
          <div className="row"><h2>Todas las estaciones</h2><Link to="/mapa">Ver en el mapa</Link></div>
          <div className="filters">
            <Segmented legend="Zona" name="region" value={region} onChange={setRegion} options={[['', 'Todas'], ...Object.entries(REGIONS)]} />
            <Select label={<span className="sr">Ordenar por</span>} value={sort} onChange={(e) => setSort(e.target.value)}
              options={Object.entries(SORTS).filter(([, [, , source]]) => !source || has(source)).map(([key, [text]]) => [key, text])} />
          </div>
          <ErrorNotice error={overview.error} retry={overview.reload} />
          <ErrorNotice error={favorites.error} />
          <table className="resorts">
              <thead><tr>
                <th><span className="sr">Favorita</span></th><th>Estación</th>{slopes && <><th>Hoy</th><th>Pistas abiertas</th></>}
                <th className="r">Nieve</th><th className="r">Temperatura</th><th className="r">Viento</th>{has('afluencia') && <th className="r">Gente</th>}
              </tr></thead>
              <tbody>{shown.map((i) => <Row key={i.resort.id} item={i} mine={favorites.has(i.resort.id)} toggle={favorites.toggle} has={has} />)}</tbody>
          </table>
        </section>
      </div>
    </>
  )
}

/** Si hay cortes o nieve en los accesos de una favorita, se dice en su tarjeta. */
function Alert({ items }) {
  if (!items.length) return <span>Accesos: sin cortes ni nieve</span>
  const first = items[0]
  const text = first.type === 'corte' ? 'Carretera cortada' : first.description.toLowerCase().includes('cadenas') || first.description.includes('cadenes') ? 'Cadenas' : 'Nieve o hielo'
  return <span className="alert-text">⚠ {text}{first.road && ` en la ${first.road}`}{items.length > 1 && ` y ${items.length - 1} más`}</span>
}

/** Lo primero que ve quien tiene favoritas: como estan hoy. */
const Mine = ({ items, trips, alerts, has }) => (
  <>
    <h1>{items.length === 1 ? 'Tu estación, hoy' : 'Tus estaciones, hoy'}</h1>
    <ul className="mine">{items.map((i) => (
      <li key={i.resort.id}><Link to={`/estacion/${i.resort.id}`}>
        <strong>{i.resort.name}</strong>
        {has('pistas') && <Light item={i} />}
        {has('pistas') && <span>{i.slopes?.slopes_open == null ? 'Pistas: sin dato' : `${i.slopes.slopes_open} de ${i.slopes.slopes_total} pistas`}</span>}
        <span>Nieve: {num(i.weather?.snow_depth_cm, ' cm')}</span>
        {!has('pistas') && i.weather && <span>De {num(i.weather.temp_min_c)} a {num(i.weather.temp_max_c)} °C</span>}
        {has('afluencia') && <span>Gente: {CROWD[i.crowd_level]?.toLowerCase() ?? 'sin dato'}</span>}
        {alerts && <Alert items={alerts.filter((a) => a.resorts.includes(i.resort.id))} />}
        {trips && <span>Ir y volver: {eur([...trips.items, ...trips.excluded].find((t) => t.resort.id === i.resort.id)?.trip.total_eur)}</span>}
      </Link></li>
    ))}</ul>
  </>
)

function Row({ item, mine, toggle, has }) {
  const { resort, slopes, weather, light } = item
  const why = light.color === 'yellow' || (light.color === 'red' && slopes.is_open) ? light.reasons.join('. ') : ''
  return (
    <tr>
      <td><button type="button" className="star" aria-pressed={mine} aria-label={`${resort.name}, favorita`} onClick={() => toggle(resort.id)}>{mine ? '★' : '☆'}</button></td>
      <td className="name"><Link to={`/estacion/${resort.id}`}>{resort.name}</Link><div className="small muted">{REGIONS[resort.region]}</div></td>
      {has('pistas') && <><td className="status"><Light item={item} /><div className="small muted">{why}</div></td>
      <td data-label="Pistas">{slopes?.slopes_open == null ? 'Sin dato' : <>{slopes.slopes_open} de {slopes.slopes_total}<Bar value={slopes.slopes_open_pct} /></>}</td></>}
      <td className="r" data-label="Nieve">{num(weather?.snow_depth_cm, ' cm')}{weather?.snowfall_cm > 0 && <div className="small muted">+{dec(weather.snowfall_cm)} hoy</div>}</td>
      <td className="r" data-label="Temperatura">{weather ? `${num(weather.temp_min_c)} a ${num(weather.temp_max_c)} °C` : 'Sin dato'}</td>
      <td className="r" data-label="Viento">{num(weather?.wind_max_kmh, ' km/h')}</td>
      {has('afluencia') && <td className="r" data-label="Gente">{CROWD[item.crowd_level] ?? 'Sin dato'}</td>}
    </tr>
  )
}
