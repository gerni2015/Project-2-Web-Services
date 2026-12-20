# ETL de pistas y estado de las estaciones (LiftRadar)

## Para qué
`resort_status` está vacía: Hoy y Mapa enseñan la nieve en lugar de las pistas abiertas y Planificar no sabe
qué estaciones abren. Este ETL la llena con datos reales para que esas partes aparezcan solas.

## Fuente
LiftRadar, `https://liftradar.eu/json/index.json`: un fichero con todas las estaciones de Europa, sin clave,
CC BY 4.0 (hay que citar "LiftRadar (liftradar.eu)"). Trae las 12 estaciones con nuestros mismos ids.
Ellos actualizan 3 veces al día; piden leer como mucho una vez por hora y mandar un User-Agent con el nombre.

## Enfoques considerados
1. **LiftRadar** (elegido): una petición, datos sacados de los partes de las propias estaciones, licencia clara.
2. Leer la web de cada estación: 12 lectores frágiles.
3. Estimar con la nieve de Open-Meteo: no son datos reales, y la web solo enseña datos reales.

## Qué se hace
- Fuente `pistas` en `SOURCES` de `etl.py`, colección `resort_status`, clave `(resort_id, measured_at)`.
- `extract`: una petición a `index.json`, cada hora como meteo (`ETL_MINUTES`).
- `transform`, por cada una de nuestras 12 estaciones:
  - `measured_at` = `checked_at` de LiftRadar (en UTC). Si no cambia entre lecturas, se actualiza el mismo documento.
  - `is_open`: `open` → true, `closed` → false, `no_report` → None.
  - `lifts_open/total`, `slopes_open/total`, `slopes_open_pct` calculado.
  - Campos nuevos en el contrato: `slopes_open_km`, `slopes_total_km`, `avalanche_level` (1-5 o None).
  - Un valor que falta o no es creíble queda en None. Una estación que no viene no se guarda.
- Al cargar se borran los datos de ejemplo de pistas y se vacía la caché (ya lo hace `run`).
- Web: la pestaña Fuentes de Administración enseña las dos fuentes; crédito de LiftRadar;
  en la ficha de la estación, km abiertos y peligro de aludes.
- Tests con LiftRadar simulado; README actualizado.

## Fuera
Afluencia, carburantes y carreteras (otros ETL). Historial de 365 días de LiftRadar.

## Decisiones mías (revisables)
- Se usa `index.json` y no los 12 ficheros por estación: una sola petición, como meteo.
- User-Agent genérico de la app, sin datos personales.
