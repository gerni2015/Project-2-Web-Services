# Puntos de recarga eléctrica y coche sin depósito ni coste — diseño corto

**Por qué.** Quien va en coche eléctrico también va a la nieve y la web solo le hablaba de gasolineras.
Además, el depósito, las personas y el precio del viaje complicaban los formularios y la persona no los quiere.

## Qué cambia

- **El coche** son solo dos cosas: ciudad de salida y tipo (Eléctrico, Diésel, Gasolina 95, Gasolina 98).
  Fuera consumo, depósito, nivel del depósito y personas.
- **Ningún precio de viaje**, ni en gasolina ni en eléctrico: fuera `/analytics/trip-cost`, el coste de la ruta,
  el «Ir y volver: X €» de Hoy y la calculadora de Carburantes.
- **Mi ruta:** km, tiempo, tráfico y, en el mapa, las gasolineras o los cargadores del camino, con uno recomendado.
  - Gasolina: la más barata con desvío de menos de 5 km (empate: menos desvío; si ninguna cumple, la de menos desvío).
  - Eléctrico: un cargador rápido (≥ 50 kW) con el menor desvío; si no hay, el más potente.
- **Planificar:** «Gastar poco» pasa a «Más cerca» (menos km). La parte `price` del score pasa a ser `near`.
- **Carburantes:** con Eléctrico, los cargadores del camino con potencia, conectores y operador, sin gráfico.
- **Ficha de la estación:** «Cómo llegar» con km y tiempo desde la ciudad y dónde repostar o cargar por el camino.
- **Mapa:** con Eléctrico, los cargadores.

## La fuente nueva: ETL `recarga`

- DGT, `https://nap.dgt.es/datex2/v3/miterd/EnergyInfrastructureTablePublication/electrolineras.xml`,
  DATEX II v3, CC-BY, unos 85 MB, una vez al día. No trae precios.
- Solo Aragón y Cataluña (unos 2.800 puntos) en `charging_points`, uno por `site_id`.
  Campos: site_id, name, location (GeoJSON), address, town, province, region, operator, max_kw, points,
  connectors (tipos legibles), hours, updated_at (el `lastUpdated` de la fuente), seen_at.
- Lectura con `iterparse`, limpiando cada sitio: el XML entero en árbol ocuparía más de 1 GB.
- Lo que deja de salir se borra tras una carga buena (no es histórico).
- La misma maquinaria que las otras: historial, 202, upsert idempotente, circuit breaker, `count` = sitios del XML.
- Aviso: la web de pruebas de la DGT marca este XML «A EXTINGUIR 01/01/2027». Se dice en el README.

## Enfoques considerados

1. **XML de la DGT/MITERD (elegido):** oficial, sin clave, ya trae potencia y conectores.
2. Open Charge Map: pide clave y tiene menos puntos en España.
3. OpenStreetMap (Overpass): sin potencia fiable y con límites de uso.

## Lo que queda al constructor

Textos de pantalla, nombres internos y el detalle del orden de las listas.
