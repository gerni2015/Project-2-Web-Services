const nf = (digits) => new Intl.NumberFormat('es-ES', { maximumFractionDigits: digits, signDisplay: 'negative' })
const whole = nf(0), one = nf(1)
const euros = new Intl.NumberFormat('es-ES', { style: 'currency', currency: 'EUR' })

export const num = (v, unit = '') => (v == null ? 'Sin dato' : `${whole.format(v)}${unit}`)
export const dec = (v, unit = '') => (v == null ? 'Sin dato' : `${one.format(v)}${unit}`)
export const eur = (v) => (v == null ? 'Sin dato' : euros.format(v))
export const litre = (v) => `${v.toFixed(3).replace('.', ',')} €/l`
export const kw = (v) => (v == null ? 'potencia sin dato' : `${whole.format(v)} kW`)
export const FAST_KW = 50 // desde aqui, carga rapida

// "2026-12-15" es un dia, no un instante: se lee como fecha local.
const asDay = (text) => new Date(`${text}T12:00:00`)
export const day = (text, options = { day: 'numeric', month: 'short' }) => asDay(text).toLocaleDateString('es-ES', options)
export const longDay = (text) => day(text, { weekday: 'long', day: 'numeric', month: 'long' })
export const moment = (iso) => new Date(iso).toLocaleString('es-ES', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export function isoDay(offset = 0) {
  const d = new Date()
  d.setDate(d.getDate() + offset)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export const duration = (m) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`)

export const ago = (hours) => {
  if (hours == null) return 'sin datos'
  if (hours < 1) return 'hace menos de 1 h'
  return hours < 48 ? `hace ${Math.round(hours)} h` : `hace ${Math.round(hours / 24)} días`
}

export const REGIONS = { aragon: 'Aragón', catalunya: 'Catalunya', andorra: 'Andorra' }
export const CROWD = { 1: 'Poca', 2: 'Media', 3: 'Mucha' }
// Escala europea de peligro de aludes
export const AVALANCHE = { 1: 'Débil', 2: 'Limitado', 3: 'Notable', 4: 'Fuerte', 5: 'Muy fuerte' }
export const EXPECTED = { low: 'Poca gente', medium: 'Gente media', high: 'Mucha gente' }
export const CALENDAR = { low: 'Día laborable', medium: 'Fin de semana', high: 'Festivo o vacaciones' }
export const SOURCES = { pistas: 'Pistas', meteo: 'Nieve y tiempo', afluencia: 'Gente', carburantes: 'Carburantes', trafico: 'Tráfico', recarga: 'Puntos de recarga' }
export const FUELS = { electric: 'Eléctrico', diesel: 'Diésel', gas95: 'Gasolina 95', gas98: 'Gasolina 98' }
export const lightLabel = (item) =>
  item.slopes?.is_open === false ? 'Cerrada' : { green: 'Buen día', yellow: 'Con pegas', red: 'Mal día', unknown: 'Sin informar' }[item.light.color]
