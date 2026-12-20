import { useState } from 'react'
import { CROWD, day, dec, litre, num } from '../format.js'

const Swatch = ({ color, children }) => <span><i className="swatch" style={{ background: `var(${color})` }} />{children}</span>

const linePath = (points) =>
  points.reduce((d, p, i) => (p ? `${d}${points[i - 1] ? 'L' : 'M'}${p[0]} ${p[1]}` : d), '')

/** Nieve y pistas en un mismo eje: el espesor se expresa como % de su maximo del
    periodo. Asi se comparan las dos curvas sin usar dos escalas distintas. */
export function SnowSlopesChart({ data }) {
  const { series } = data
  const [at, setAt] = useState(null)
  const max = Math.max(...series.map((p) => p.snow_depth_cm ?? 0))
  const both = series.some((p) => p.slopes_open_pct != null) // sin datos de pistas, solo la nieve, en cm
  if (!max || (both && !data.paired_days)) return <p className="notice">No hay datos suficientes en estas fechas. Prueba con otro periodo.</p>

  const W = 820, H = 300, L = 56, R = 12, T = 14, B = 30
  const step = (W - L - R) / Math.max(1, series.length - 1)
  const x = (i) => L + i * step
  const y = (pct) => T + (1 - pct / 100) * (H - T - B)
  const snow = series.map((p, i) => (p.snow_depth_cm == null ? null : [x(i), y((100 * p.snow_depth_cm) / max)]))
  const slopes = series.map((p, i) => (p.slopes_open_pct == null ? null : [x(i), y(p.slopes_open_pct)]))
  const every = Math.ceil(series.length / 7)
  const point = at == null ? null : series[at]
  const clamp = (i) => Math.max(0, Math.min(series.length - 1, i))

  const move = (event) => {
    const box = event.currentTarget.getBoundingClientRect()
    setAt(clamp(Math.round((((event.clientX - box.left) / box.width) * W - L) / step)))
  }
  const keys = (event) => {
    const jump = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
    if (!jump) return
    event.preventDefault()
    setAt((i) => clamp((i ?? series.length) + jump))
  }

  return (
    <figure>
      <div className="legend" style={{ marginTop: '1rem' }}>
        <Swatch color="--blue">Espesor de nieve{both && ` (100 % = ${num(max)} cm)`}</Swatch>
        {both && <Swatch color="--orange">Pistas abiertas</Swatch>}
      </div>
      <div className="chart">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" tabIndex="0" onPointerMove={move} onPointerLeave={() => setAt(null)}
          onKeyDown={keys} onBlur={() => setAt(null)}
          aria-label={`Espesor de nieve ${both ? 'y pistas abiertas ' : ''}por día. Los valores están en la tabla de debajo.`}>
          {[0, 25, 50, 75, 100].map((v) => (
            <g key={v}><path className="grid" d={`M${L} ${y(v)}H${W - R}`} /><text x={L - 8} y={y(v) + 4} textAnchor="end">{both ? `${v} %` : num((max * v) / 100, ' cm')}</text></g>
          ))}
          {series.map((p, i) => i % every === 0 && <text key={p.date} x={x(i)} y={H - 8} textAnchor="middle">{day(p.date)}</text>)}
          <path d={linePath(snow)} fill="none" stroke="var(--blue)" strokeWidth="2.5" strokeLinejoin="round" />
          <path d={linePath(slopes)} fill="none" stroke="var(--orange)" strokeWidth="2.5" strokeLinejoin="round" />
          {point && <path d={`M${x(at)} ${T}V${H - B}`} stroke="var(--ink)" />}
          {point && [[snow[at], '--blue'], [slopes[at], '--orange']].map(([p, color]) => p && (
            <circle key={color} cx={p[0]} cy={p[1]} r="5" fill={`var(${color})`} stroke="#fff" strokeWidth="2" />
          ))}
        </svg>
        {point && (
          <div className="tip" style={{ left: `${Math.min(86, Math.max(14, (100 * x(at)) / W))}%` }}>
            <b>{day(point.date, { weekday: 'short', day: 'numeric', month: 'short' })}</b>
            Nieve: {num(point.snow_depth_cm, ' cm')}{both && <><br />Pistas: {num(point.slopes_open_pct, ' %')}</>}
          </div>
        )}
      </div>
      <details>
        <summary>Ver los datos en una tabla</summary>
        <div className="scroll">
          <table>
            <thead><tr><th>Día</th><th className="r">Espesor</th><th className="r">Nieve nueva</th>{both && <th className="r">Pistas abiertas</th>}</tr></thead>
            <tbody>{series.map((p) => (
              <tr key={p.date}>
                <td>{day(p.date)}</td><td className="r">{num(p.snow_depth_cm, ' cm')}</td>
                <td className="r">{dec(p.snowfall_cm, ' cm')}</td>{both && <td className="r">{num(p.slopes_open_pct, ' %')}</td>}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}

/** Afluencia media (1 a 3) en laborable y en festivo, segun la nieve de la vispera. */
export function CrowdChart({ groups }) {
  const W = 720, LEFT = 150, RIGHT = 40, ROW = 62, bottom = groups.length * ROW
  const x = (level) => LEFT + ((level - 1) / 2) * (W - LEFT - RIGHT)
  const summary = groups.map((g) => `${g.snowfall}: laborable ${dec(g.weekday.crowd_level)}, festivo ${dec(g.weekend.crowd_level)}`)
  return (
    <figure>
      <div className="legend">
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><circle cx="6" cy="6" r="5.5" fill="var(--blue)" /></svg>Laborable</span>
        <span><svg viewBox="0 0 12 12" aria-hidden="true"><rect width="12" height="12" rx="2" fill="var(--orange)" /></svg>Fin de semana o festivo</span>
      </div>
      <div className="chart">
        <svg viewBox={`0 0 ${W} ${bottom + 30}`} role="img" aria-label={summary.join('. ')}>
          {[1, 2, 3].map((v) => (
            <g key={v}><path className="grid" d={`M${x(v)} 0V${bottom}`} /><text x={x(v)} y={bottom + 20} textAnchor="middle">{CROWD[v]}</text></g>
          ))}
          {groups.map((g, i) => {
            const y = i * ROW + 30, a = g.weekday.crowd_level, b = g.weekend.crowd_level
            return (
              <g key={g.snowfall}>
                <text className="label" x="0" y={y + 4}>{g.snowfall}</text>
                {a != null && b != null && <path d={`M${x(a)} ${y}H${x(b)}`} stroke="var(--shadow)" strokeWidth="4" />}
                {a != null && (
                  <g><title>{`${dec(a)} de media en ${g.weekday.days} días`}</title>
                    <circle cx={x(a)} cy={y} r="8" fill="var(--blue)" stroke="#fff" strokeWidth="2" />
                    <text x={x(a)} y={y - 13} textAnchor="middle">{dec(a)}</text></g>
                )}
                {b != null && (
                  <g><title>{`${dec(b)} de media en ${g.weekend.days} días`}</title>
                    <rect x={x(b) - 8} y={y - 8} width="16" height="16" rx="3" fill="var(--orange)" stroke="#fff" strokeWidth="2" />
                    <text x={x(b)} y={y + 24} textAnchor="middle">{dec(b)}</text></g>
                )}
              </g>
            )
          })}
        </svg>
      </div>
    </figure>
  )
}

/** Peticiones por hora o por dia; la parte roja son errores. */
export function UsageChart({ timeline, unit }) {
  const [at, setAt] = useState(null)
  const W = 820, H = 200, B = 26
  const max = Math.max(...timeline.map((t) => t.requests), 1)
  const slot = Math.min(60, W / timeline.length)
  const every = Math.ceil(60 / slot)
  const size = (n) => (n / max) * (H - B - 6)
  const label = (t) => new Date(t.time).toLocaleString('es-ES', unit === 'hour'
    ? { hour: '2-digit', minute: '2-digit' } : { day: 'numeric', month: 'short' })
  const over = at != null && timeline[at]
  return (
    <figure>
      <div className="legend" style={{ marginTop: '1rem' }}>
        <Swatch color="--blue">Correctas</Swatch><Swatch color="--red">Con error</Swatch>
      </div>
      <div className="chart">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" onPointerLeave={() => setAt(null)}
          aria-label={`Peticiones por ${unit === 'hour' ? 'hora' : 'día'}. El máximo es ${max}.`}>
          <path className="grid" d={`M0 ${H - B}H${W}`} />
          {timeline.map((t, i) => {
            const bad = size(t.errors), good = size(t.requests - t.errors), x = i * slot
            return (
              <g key={t.time} onPointerEnter={() => setAt(i)}>
                <rect x={x} width={slot} height={H} fill="transparent" />
                <rect x={x + slot * 0.15} y={H - B - bad} width={slot * 0.7} height={bad} fill="var(--red)" />
                <rect x={x + slot * 0.15} y={H - B - bad - good - (bad ? 2 : 0)} width={slot * 0.7} height={good} rx="3" fill="var(--blue)" />
                {i % every === 0 && <text x={x + slot / 2} y={H - 8} textAnchor="middle">{label(t)}</text>}
              </g>
            )
          })}
        </svg>
        {over && (
          <div className="tip" style={{ left: `${Math.min(88, Math.max(12, (100 * (at + 0.5) * slot) / W))}%` }}>
            <b>{label(over)}</b>{over.requests} peticiones, {over.errors} con error
          </div>
        )}
      </div>
    </figure>
  )
}

/** Precio medio y minimo de cada dia. El eje no empieza en cero: aqui importan los centimos. */
export function PriceChart({ history }) {
  const [at, setAt] = useState(null)
  if (history.length < 2) return <p className="notice">Todavía no hay días suficientes para dibujar la evolución.</p>
  const W = 820, H = 260, L = 64, R = 12, T = 14, B = 30
  const lo = Math.floor(Math.min(...history.map((p) => p.min)) * 20) / 20
  const hi = Math.ceil(Math.max(...history.map((p) => p.avg)) * 20) / 20
  const step = (W - L - R) / (history.length - 1)
  const x = (i) => L + i * step
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B)
  const ticks = Array.from({ length: Math.round((hi - lo) / 0.05) + 1 }, (_, i) => lo + i * 0.05)
  const every = Math.ceil(history.length / 7)
  const point = at == null ? null : history[at]
  const clamp = (i) => Math.max(0, Math.min(history.length - 1, i))
  const move = (event) => {
    const box = event.currentTarget.getBoundingClientRect()
    setAt(clamp(Math.round((((event.clientX - box.left) / box.width) * W - L) / step)))
  }
  const keys = (event) => {
    const jump = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
    if (!jump) return
    event.preventDefault()
    setAt((i) => clamp((i ?? history.length) + jump))
  }
  return (
    <figure>
      <div className="legend" style={{ marginTop: '1rem' }}>
        <Swatch color="--blue">Precio medio</Swatch><Swatch color="--orange">La más barata del día</Swatch>
      </div>
      <div className="chart">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" tabIndex="0" onPointerMove={move} onPointerLeave={() => setAt(null)} onKeyDown={keys} onBlur={() => setAt(null)}
          aria-label={`Precio por día. La media ha pasado de ${litre(history[0].avg)} a ${litre(history.at(-1).avg)}. Los valores están en la tabla de debajo.`}>
          {ticks.map((v) => (
            <g key={v}><path className="grid" d={`M${L} ${y(v)}H${W - R}`} /><text x={L - 8} y={y(v) + 4} textAnchor="end">{v.toFixed(2).replace('.', ',')} €</text></g>
          ))}
          {history.map((p, i) => i % every === 0 && <text key={p.date} x={x(i)} y={H - 8} textAnchor="middle">{day(p.date)}</text>)}
          {[['avg', '--blue'], ['min', '--orange']].map(([key, color]) => (
            <path key={key} d={linePath(history.map((p, i) => [x(i), y(p[key])]))} fill="none" stroke={`var(${color})`} strokeWidth="2.5" strokeLinejoin="round" />
          ))}
          {point && <path d={`M${x(at)} ${T}V${H - B}`} stroke="var(--ink)" />}
          {point && [['avg', '--blue'], ['min', '--orange']].map(([key, color]) => (
            <circle key={key} cx={x(at)} cy={y(point[key])} r="5" fill={`var(${color})`} stroke="#fff" strokeWidth="2" />
          ))}
        </svg>
        {point && (
          <div className="tip" style={{ left: `${Math.min(86, Math.max(14, (100 * x(at)) / W))}%` }}>
            <b>{day(point.date, { weekday: 'short', day: 'numeric', month: 'short' })}</b>
            Media: {litre(point.avg)}<br />Más barata: {litre(point.min)}
          </div>
        )}
      </div>
      <details>
        <summary>Ver los datos en una tabla</summary>
        <table>
          <thead><tr><th>Día</th><th className="r">Media</th><th className="r">Más barata</th></tr></thead>
          <tbody>{history.map((p) => <tr key={p.date}><td>{day(p.date)}</td><td className="r">{litre(p.avg)}</td><td className="r">{litre(p.min)}</td></tr>)}</tbody>
        </table>
      </details>
    </figure>
  )
}
