import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef, useState } from 'react'

const OSM = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
const SHAPES = {
  green: '<circle cx="10" cy="10" r="9" fill="var(--green)"/>',
  yellow: '<path d="M10 1.5 19 18H1z" fill="var(--yellow)"/>',
  red: '<rect x="1.5" y="1.5" width="17" height="17" rx="2" fill="var(--red)"/>',
  unknown: '<circle cx="10" cy="10" r="7.5" fill="#fff" stroke="var(--unknown)" stroke-width="3"/>',
}

// El texto entra con textContent: los nombres vienen de fuera y no deben leerse como HTML.
function icon({ kind, color, text, selected }) {
  const pin = document.createElement('span')
  pin.className = `pin ${kind}${selected ? ' selected' : ''}`
  if (kind === 'resort') pin.innerHTML = `<svg viewBox="0 0 20 20" aria-hidden="true">${SHAPES[color]}</svg>`
  if (text) pin.append(Object.assign(document.createElement('span'), { textContent: text }))
  return L.divIcon({ html: pin, className: 'pin-box', iconSize: [0, 0] })
}

/** markers: { id, lat, lon, kind: resort|price|dot|start, color, text, title, selected, onClick } */
export default function LeafletMap({ markers = [], line, dashed, pistes, view, label, big }) {
  const box = useRef(null), map = useRef(null), layer = useRef(null), latest = useRef(markers)
  const [broken, setBroken] = useState(false)
  const [far, setFar] = useState(Boolean(big))
  latest.current = markers

  useEffect(() => {
    const m = L.map(box.current, { zoomControl: false, scrollWheelZoom: Boolean(big), minZoom: 6, maxZoom: 17, zoomSnap: 0.5 })
    m.on('zoomend', () => setFar(Boolean(big) && m.getZoom() < 9.5))
    L.control.zoom({ zoomInTitle: 'Acercar', zoomOutTitle: 'Alejar' }).addTo(m)
    m.setView([42.5, 0.8], 8)
    let loaded = 0, failed = 0
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19, attribution: OSM })
      .on('tileload', () => { loaded += 1; setBroken(false) })
      .on('tileerror', () => { failed += 1; if (!loaded && failed > 3) setBroken(true) })
      .addTo(m)
    if (pistes) {
      L.tileLayer('https://tiles.opensnowmap.org/pistes/{z}/{x}/{y}.png', {
        maxZoom: 18, attribution: 'Pistas: <a href="https://www.opensnowmap.org">OpenSnowMap</a>',
      }).addTo(m)
    }
    layer.current = L.layerGroup().addTo(m)
    map.current = m
    const watch = new ResizeObserver(() => m.invalidateSize())
    watch.observe(box.current)
    return () => { watch.disconnect(); m.remove(); map.current = null }
  }, [pistes, big])

  const drawn = JSON.stringify([markers, line, dashed])
  useEffect(() => {
    layer.current.clearLayers()
    if (line) {
      L.polyline(line, { color: '#fff', weight: 8, interactive: false }).addTo(layer.current)
      L.polyline(line, { color: '#1450b8', weight: 4, dashArray: dashed ? '9 8' : undefined, interactive: false }).addTo(layer.current)
    }
    for (const m of latest.current) {
      const marker = L.marker([m.lat, m.lon], {
        icon: icon(m), interactive: Boolean(m.onClick), keyboard: Boolean(m.onClick),
        zIndexOffset: m.selected ? 2000 : { resort: 1000, start: 900, price: 500 }[m.kind] ?? 0,
      }).addTo(layer.current)
      if (m.onClick) marker.on('click', () => latest.current.find((x) => x.id === m.id)?.onClick())
      marker.getElement()?.setAttribute('aria-label', m.title ?? m.text ?? '')
      if (m.title) marker.getElement()?.setAttribute('title', m.title)  // se ve al pasar el raton
    }
  }, [drawn, pistes, big]) // eslint-disable-line

  // Solo se vuelve a encuadrar cuando cambia lo que hay que ver, no al pulsar un punto.
  const frame = JSON.stringify(view)
  useEffect(() => {
    if (!view?.length) return
    if (view.length === 1) map.current.setView(view[0], 12, { animate: false })
    else map.current.fitBounds(view, { padding: [30, 30], maxZoom: 11, animate: false })
  }, [frame, pistes, big]) // eslint-disable-line

  return (
    <div className={`map${big ? ' big' : ''}${far ? ' far' : ''}`} role="region" aria-label={label}>
      <div ref={box} />
      {broken && <p className="map-note">No se ha podido cargar el fondo del mapa. Los puntos están en su sitio.</p>}
    </div>
  )
}
