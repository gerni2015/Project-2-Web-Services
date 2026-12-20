import { Link } from 'react-router-dom'
import { lightLabel, num } from '../format.js'
import { lightColor } from './ui.jsx'

/* El Pirineo visto desde el sur. Horizontal: longitud. Vertical: altitud, a escala.
   Cada baliza va de la cota baja a la alta de la estacion y se llena segun el % de
   pistas abiertas. Si dos estaciones se tapan, se separan sin cambiar el orden. */
const W = 1200, H = 366, GROUND = 298
const lonX = (lon) => ((lon + 0.78) / 3.02) * W
const altY = (m) => GROUND - ((m - 1300) / (3450 - 1300)) * 262

// Cimas reales: nombre, longitud, altitud. Las que llevan `true` se rotulan.
const PEAKS = [
  ['Anie', -0.72, 2504], ['Bisaurín', -0.63, 2670], ["Midi d'Ossau", -0.44, 2884], ['Balaitús', -0.29, 3144, true],
  ['Vignemale', -0.147, 3298, true], ['Monte Perdido', 0.034, 3355, true], ['La Munia', 0.13, 3133],
  ['Suelza', 0.31, 2973], ['Posets', 0.435, 3375, true], ['Aneto', 0.657, 3404, true], ['Besiberri', 0.82, 3023],
  ['Peguera', 1.02, 2983], ["Pica d'Estats", 1.398, 3143, true], ['Serrère', 1.6, 2913],
  ['Carlit', 1.932, 2921, true], ['Puigmal', 2.117, 2910, true], ['Bastiments', 2.25, 2881],
]

// Ruido fijo: la montana sale siempre igual.
const wobble = (i) => { const s = Math.sin(i * 127.1) * 43758.5453; return s - Math.floor(s) }

function ridge() {
  const points = [[-20, altY(2100)]]
  let faces = ''
  PEAKS.forEach(([, lon, alt], i) => {
    const next = PEAKS[i + 1]
    const x = lonX(lon), y = altY(alt), nx = next ? lonX(next[1]) : W + 30
    const low = altY(Math.min(alt, next?.[2] ?? 2500) - 260 - wobble(i) * 190)
    const vx = x + (nx - x) * (0.42 + wobble(i + 40) * 0.2)
    points.push([x, y])
    // Antecimas: hombros en la bajada y en la subida, para que no sea un triangulo liso.
    const uy = next ? altY(next[2]) : altY(2300)
    if (nx - x > 34) points.push([x + (vx - x) * 0.4, y + (low - y) * 0.6], [x + (vx - x) * 0.56, y + (low - y) * 0.5])
    points.push([vx, low])
    if (nx - vx > 26) points.push([vx + (nx - vx) * 0.45, low + (uy - low) * 0.5], [vx + (nx - vx) * 0.6, low + (uy - low) * 0.42])
    // Cara en sombra: baja de la cima por la arista y se deshace antes del valle.
    const down = (f) => y + (GROUND - y) * f
    faces += `M${x} ${y}L${vx} ${low}L${vx - (vx - x) * 0.18} ${down(0.5)}L${x + (vx - x) * 0.5} ${down(0.4 + wobble(i + 3) * 0.1)}L${x + (vx - x) * 0.3} ${down(0.62 + wobble(i + 5) * 0.12)}L${x - 3} ${down(0.36)}L${x + 5} ${down(0.2)}Z`
  })
  points.push([W + 30, altY(2300)])
  return { line: `M-20 ${H}L${points.map((p) => p.join(' ')).join('L')}L${W + 30} ${H}Z`, faces }
}
const NEAR = ridge()
const FAR = `M-20 ${H}L${Array.from({ length: 32 }, (_, i) =>
  `${-20 + i * 40} ${altY(2650 + (i % 2 ? 170 : -170) + wobble(i + 70) * 420)}`).join('L')}L${W + 20} ${H}Z`

function spread(resorts, gap = 79, edge = 44) {
  const xs = resorts.map((r) => lonX(r.lon))
  for (let turn = 0; turn < 300; turn++) {
    for (let i = 1; i < xs.length; i++) {
      const lack = gap - (xs[i] - xs[i - 1])
      if (lack > 0) { xs[i - 1] -= lack / 2; xs[i] += lack / 2 }
    }
    xs[0] = Math.max(xs[0], edge)
    xs[xs.length - 1] = Math.min(xs[xs.length - 1], W - edge)
  }
  return xs
}

/** `items`: respuesta de /analytics/overview, o [{ resort }] para ensenar solo el mapa.
    `bySnow`: sin datos de pistas, la baliza se llena con el espesor de nieve. */
export default function Range({ items, bySnow, isFavorite = () => false }) {
  const sorted = [...items].sort((a, b) => a.resort.lon - b.resort.lon)
  const xs = spread(sorted.map((i) => i.resort))
  return (
    <div className="range">
      <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label="Las estaciones del Pirineo, de oeste a este">
        <path d={FAR} fill="var(--far)" />
        <path d={NEAR.line} fill="var(--snow)" />
        <path d={NEAR.faces} fill="var(--shade)" />
        {PEAKS.filter((p) => p[3]).map(([name, lon, alt]) => (
          <text key={name} className="peak" x={lonX(lon)} y={altY(alt) - 10}>{name}</text>
        ))}
        {sorted.map((item, i) => <Pole key={item.resort.id} item={item} x={xs[i]} order={i} bySnow={bySnow} favorite={isFavorite(item.resort.id)} />)}
      </svg>
    </div>
  )
}

export const FULL_SNOW = 150 // cm con los que la baliza sale llena

function Pole({ item, x, order, bySnow, favorite }) {
  const { resort, light, slopes } = item
  const top = altY(resort.top_m), base = altY(resort.base_m), height = base - top
  const depth = item.weather?.snow_depth_cm
  const pct = !bySnow ? slopes?.slopes_open_pct : depth == null ? null : Math.min(100, (100 * depth) / FULL_SNOW)
  const filled = (height - 4) * ((pct ?? 0) / 100)
  const label = !light ? `${num(resort.top_m)} m` : pct == null ? 'Sin dato' : bySnow ? num(depth, ' cm') : pct === 0 ? lightLabel(item) : num(pct, ' %')
  const body = (
    <>
      <rect className="hit" x={x - 38} y={top - 24} width="76" height={GROUND + 60 - top + 24} rx="5" fill="transparent" />
      <path d={`M${x} ${base}V${GROUND + 12}`} stroke="var(--ink)" strokeWidth="1.5" />
      <rect x={x - 8} y={top} width="16" height={height} rx="3" fill="var(--snow)" stroke="var(--ink)" strokeWidth="2" />
      {light ? (
        <>
          <rect className="pole-fill" style={{ animationDelay: `${order * 45}ms` }} x={x - 6} y={base - 2 - filled}
            width="12" height={filled} rx="1.5" fill={bySnow ? 'var(--blue)' : lightColor(light.color)} />
          {!bySnow && <circle cx={x} cy={top - 8} r="6.5" fill={light.color === 'unknown' ? 'var(--snow)' : lightColor(light.color)}
            stroke="var(--ink)" strokeWidth="2" />}
        </>
      ) : [0.1, 0.42, 0.74].map((f) => (
        <rect key={f} x={x - 7} y={top + height * f} width="14" height={height * 0.16} fill="var(--orange)" />
      ))}
      <text className="name" x={x} y={GROUND + 30}>{resort.short}</text>
      {favorite && <text className="fav" x={x + 13} y={base - 2} aria-hidden="true">★</text>}
      <text className="pct" x={x} y={GROUND + 49}>{label}</text>
    </>
  )
  if (!light) return <g>{body}</g>
  const detail = pct == null ? 'sin dato de pistas' : `${num(pct)} % de las pistas abiertas`
  const spoken = bySnow ? `nieve: ${num(depth, ' cm')}` : `${lightLabel(item)}, ${detail}`
  return <Link to={`/estacion/${resort.id}`} aria-label={`${resort.name}: ${spoken}`}>{body}</Link>
}
