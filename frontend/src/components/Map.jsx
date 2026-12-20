import { Suspense, lazy } from 'react'

// Leaflet pesa bastante: solo se descarga al abrir una pantalla con mapa.
const LeafletMap = lazy(() => import('./LeafletMap.jsx'))

export default function Map(props) {
  return (
    <Suspense fallback={<div className={`map${props.big ? ' big' : ''}`}><p className="map-note">Cargando el mapa…</p></div>}>
      <LeafletMap {...props} />
    </Suspense>
  )
}

/** Marcador sin semaforo, para cuando no hay datos de pistas. */
export const placeMarker = (item, extra) => ({
  id: item.resort.id, lat: item.resort.lat, lon: item.resort.lon, kind: 'start', text: item.resort.short, ...extra,
})

export const resortMarker = (item, extra) => ({
  id: item.resort.id, lat: item.resort.lat, lon: item.resort.lon, kind: 'resort', color: item.light.color, text: item.resort.short, ...extra,
})
