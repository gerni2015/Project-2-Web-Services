# Pyrenees Snow

Estado de las estaciones de esquí de Aragón, Catalunya y Andorra: pistas, nieve, gente, qué día ir,
cómo llegar y dónde repostar o cargar el coche eléctrico. Proyecto 2 de Computación Distribuida, Universitat de Lleida, 2026-27.

## Arrancar

Hace falta [Docker Desktop](https://www.docker.com/products/docker-desktop/) abierto. La primera vez,
crea el fichero de configuración y cambia las claves:

```powershell
Copy-Item .env.example .env
```

Y siempre, un solo comando:

```powershell
docker compose up --build
```

| Qué | Dónde |
|---|---|
| Web | http://localhost:3000 |
| API y documentación | http://localhost:8000/docs |
| Locust (prueba de carga) | http://localhost:8089, si se arranca (ver «Prueba de carga») |
| Grafana (logs) | http://localhost:3001, usuario `admin` y la clave `GRAFANA_PASSWORD` |

El primer administrador es `ADMIN_EMAIL` con `ADMIN_PASSWORD`, del `.env`. Solo se crea si no hay ninguno:
cambiar esos valores después no cambia su clave (se cambia en la web, en "Tu cuenta").

Para apagar: `docker compose down`. Para borrar también los datos: `docker compose down -v`.

### Si falla la descarga de librerías (CERTIFICATE_VERIFY_FAILED)

Algunos antivirus (Avast, por ejemplo) y redes de empresa firman el tráfico HTTPS con su propio
certificado. Exporta ese certificado raíz en formato Base64 (`certmgr.msc`, Entidades de certificación
raíz de confianza) y guárdalo como `backend/certs/antivirus.crt` y `frontend/certs/antivirus.crt`.
Git los ignora. Se usan al construir las imágenes y para que la API y el ETL puedan llamar a OSRM, Open-Meteo y LiftRadar.

## Cómo está hecho

```
frontend/       React + Vite, servido por nginx, que reenvía /api a la API
backend/proto/  contrato gRPC del servicio de ingesta (el código se genera al construir la imagen)
backend/app/    FastAPI
  routers/      auth, users, analytics, etl, admin (y /health)
  analytics.py  consultas que cruzan colecciones
  scoring.py    fórmulas: semáforo, nota del día, planificador, correlación
  route.py      elección de la parada para repostar o cargar (fórmulas)
  routing.py    rutas por carretera, con OSRM; las de las ciudades, guardadas en routes.json
  trips.py      carburantes, recarga, ruta y planificador (consultas)
  traffic.py    avisos de tráfico: en los accesos, en la ruta y cruzados con la nieve (consultas)
  security.py   claves (argon2), JWT y permisos
  cache.py      Redis: caché y límite de peticiones
  usage.py      request_id, log de cada petición y estadísticas de uso
  etl/          trae los datos de las fuentes y los guarda, un archivo por fuente:
    comun.py    guardar, ejecutar, apuntar el resultado y programar (lo comparten todas)
    meteo.py    Open-Meteo: el tiempo, cada hora
    pistas.py   LiftRadar: pistas, remontes y aludes, cada hora
    trafico.py  formato común de una incidencia de tráfico e histórico
    dgt.py      DGT: tráfico de Aragón, cada 15 minutos
    sct.py      Servei Català de Trànsit: tráfico de Cataluña, cada 15 minutos
    carburantes.py  Ministerio: precios de las gasolineras, cada 6 horas
    recarga.py  DGT: puntos de recarga eléctrica, una vez al día
  ingestion/    servicio de ingesta por gRPC: el servidor (en el contenedor etl) y el cliente (en la API)
  external.py   llamadas a APIs externas: tiempo límite, reintento (red, 5xx y 429) y certificado
  demo.py       datos de ejemplo
  db.py         conexión, índices y formato de cada colección
backend/tests/  147 tests contra MongoDB y Redis reales
observability/  Alloy, Loki y Grafana
loadtest/       Locust
```

- **MongoDB, 3 nodos (replica set).** Una escritura se confirma cuando la tienen 2 nodos. Si cae el
  principal, los otros eligen a uno nuevo. Sin principal se puede seguir leyendo.
- **Tokens.** El de acceso dura 15 minutos. El de renovación dura 7 días, vale una sola vez y se anula al salir.
  El rol se lee de la base de datos en cada petición, así que un cambio de rol es inmediato.
- **Redis.** Guarda las respuestas de `/analytics` 60 segundos. Si cae, la API sigue sin caché.
- **Errores.** Siempre `{"error": {"code", "message", "details", "request_id"}}`. Los datos no válidos dan 400.

- **Sin cuenta se puede ver todo** menos el perfil y la administración. La cuenta sirve para guardar
  estaciones favoritas, que salen lo primero al entrar. Sin sesión, el límite de peticiones va por IP.

## Pantallas

| Pantalla | Qué hace |
|---|---|
| Hoy | Tus favoritas, la cordillera y la lista de estaciones |
| Mapa | Estaciones, gasolineras o cargadores y tráfico, con filtros |
| Mi ruta | Desde tu ubicación o una ciudad: km, tiempo, tráfico, dónde repostar o cargar y cómo está la estación |
| Planificar | Las 3 mejores opciones según nieve, gente o cercanía |
| Carburantes | Gasolineras del camino, la más barata y evolución de 30 días; con «Eléctrico», los cargadores |
| Comparar | Aragón, Catalunya y Andorra |
| Estación | Resumen, plano de pistas, tiempo y cómo llegar |

**El coche** son dos cosas: la ciudad de salida y el tipo (Eléctrico, Diésel, Gasolina 95 o 98). La web no
calcula lo que cuesta el viaje: solo dice por dónde ir, cuánto se tarda y dónde parar.

**Dónde parar** (`choose_stop` en `route.py`), entre lo que hay a menos de 5 km del camino. Gasolina: la más barata
de las que piden menos de 5 km de desvío entre ida y vuelta (si todas piden más, la que menos). Eléctrico: el
cargador rápido (50 kW o más) que menos te desvía; si no hay ninguno, el más potente. Se dan las 3 mejores.

**Ubicación.** El navegador pide permiso. Se redondea a unos 100 m, se envía en el cuerpo de un POST y no se
guarda ni sale en los logs. Fuera de `localhost`, los navegadores solo la dan con HTTPS.

**Rutas por carretera.** Salen de OSRM, con las carreteras de OpenStreetMap y sin clave. Las 72 rutas de las ciudades
a las estaciones están guardadas en `routes.json` y funcionan sin internet. A OSRM solo se le pregunta al salir
de tu ubicación o al pasar por una gasolinera: 5 s de espera, 1 reintento y, si falla, línea recta con aviso.
Es un servidor de demostración, sin garantías: para uso real habría que montar uno propio (`ROUTING_URL`).

**Mapas.** El fondo es de OpenStreetMap y el plano de pistas, de OpenSnowMap. Los descarga el navegador de quien
mira la web y hay que mantener los créditos. Sin internet, los puntos se ven pero el fondo no.

## Las fuentes y sus ETL

Seis fuentes, cada una con su ETL: `meteo` (Open-Meteo), `pistas` (LiftRadar), `dgt` y `sct` (tráfico),
`carburantes` (Ministerio) y `recarga` (DGT). El
servicio `etl` las actualiza solo, cada una a su ritmo; si una falla, prueba otra vez a los 5 minutos.

| Endpoint (solo administradores) | Qué hace |
|---|---|
| `POST /etl/{source}/run` | Lanza el ETL (gRPC `StartRun`) y contesta al momento **202** con `run_id`. Con `Idempotency-Key`, repetirla da la misma ejecución. 409 si ya está en marcha |
| `GET /etl/{source}/runs/{run_id}` | Una ejecución (gRPC `GetRun`) |
| `GET /etl/{source}/runs/{run_id}/events` | Su progreso en directo, como eventos del servidor (SSE), desde gRPC `WatchRun` |
| `GET /etl/{source}/results` | `last_run`, la última ejecución, y los datos guardados de esa fuente, por páginas (gRPC `ListResults`) |
| `GET /etl/{source}/history` | Todas las ejecuciones, por páginas (gRPC `ListRuns`) |

Cada ejecución queda en `etl_runs` con `status` (`running` mientras dura, luego `ok` o `error`), `started_at`,
`finished_at`, `duration_ms`, `fetched` (lo que trajo la fuente), `saved` (lo que se guardó) y `error`. Si el
proceso se para a medias, la ejecución se cierra como interrumpida al lanzar la siguiente.

**Llamadas a las fuentes** (`external.py`): tiempo límite en cada una; los fallos pasajeros (red, 5xx y 429,
demasiadas peticiones) se reintentan una vez, tras esperar; los demás 4xx no, porque darían lo mismo. Si una
fuente falla, se conservan sus últimos datos buenos.

**Circuit breaker** (`circuit` en `etl/comun.py`): tras 3 fallos seguidos, la fuente se deja en pausa 30 minutos.
Ni el programador ni el botón la llaman (el botón da 503 con `Retry-After`) y la web enseña sus últimos datos
buenos. Pasada la pausa se permite una sola llamada de prueba: si sale bien, todo sigue normal; si falla, otra
pausa. El estado sale del historial de ejecuciones, así que vale igual para la API y para el servicio `etl`.
Como sale del historial, la pausa sobrevive a un reinicio: por eso, al arrancar, el servicio `etl` prueba una vez
cada fuente en pausa (quien reinicia suele haber cambiado algo, como la dirección de la fuente).

`GET /health` dice, por fuente, el estado, cuándo salió bien por última vez, el último error y si está en pausa
(`circuit`: `closed`, `open` o `half_open`, y `paused_until`). En la web:
Administración, Fuentes (lanzar y ver el historial) y Estado (la salud de cada fuente).

## El servicio de ingesta por gRPC

Los ETL corren en su propio servicio, el contenedor `etl`, que hace dos cosas: el programador (cada fuente cuando
le toca) y un servidor **gRPC** en el puerto 50051. La API REST no ejecuta ningún ETL: se los pide a ese servicio.

```
navegador ──REST/SSE──> API (FastAPI) ──gRPC──> servicio de ingesta (etl) ──> fuentes externas
                          │                          │
                          └──────── MongoDB <────────┘   (los dos leen y escriben la misma base de datos)
```

**Contrato** (`backend/proto/ingestion/v1/ingestion.proto`):

| RPC | Qué hace |
|---|---|
| `StartRun(source, request_key)` → `Run` | Lanza una ejecución y contesta sin esperar. Idempotente: con el mismo `request_key`, la misma ejecución |
| `GetRun(run_id)` → `Run` | Una ejecución: estado, traídos, guardados, error, duración |
| `WatchRun(run_id)` → `stream RunEvent` | El progreso mientras dura (`fetched`, `stored`, `message`, `finished`) |
| `ListRuns(source, page, limit)` → `RunPage` | Las ejecuciones de una fuente, por páginas (`/history`) |
| `ListResults(source, page, limit)` → `ResultPage` | La última ejecución y los datos guardados, por páginas (`/results`) |

El código de Python se genera con `grpc_tools.protoc` al construir la imagen (`backend/Dockerfile`), así que no
está en git. Un cambio incompatible iría en un paquete `v2`, sin romper a quien use `v1`.

**Idempotencia.** La web manda una `Idempotency-Key` nueva cada vez que se pulsa el botón. Si la petición se
repite (un corte de red, un doble clic que llega dos veces), el servicio encuentra esa clave en `etl_runs` y
devuelve la ejecución que ya existe. Un índice único (fuente + clave) lo garantiza aunque lleguen a la vez.

**Seguridad.** El puerto 50051 no se publica (`expose`, no `ports`): solo se llega desde la red interna de
Docker. Además, cada llamada lleva el secreto compartido `INGESTION_SECRET` en los metadatos; sin él, o si no
coincide, el servicio contesta `UNAUTHENTICATED`. Va sin TLS porque no sale de la red interna.

**Logs.** Cada llamada lleva también el `request_id` de la petición. Los logs del servicio de ingesta, y los del ETL que
lanza, lo escriben: con ese número se sigue todo el recorrido. Los ETL automáticos no tienen, porque no vienen de ninguna.

**Tiempo límite y errores.** Cada llamada gRPC tiene tiempo límite (5 s; `GRPC_TIMEOUT_SECONDS`), y si en 1 s no
hay conexión, el servicio se da por caído. Los errores gRPC se pasan a HTTP en un solo sitio
(`ingestion/client.py`):

| gRPC | HTTP | Cuándo |
|---|---|---|
| `INVALID_ARGUMENT` | 400 | fuente, clave o id no válidos |
| `NOT_FOUND` | 404 | no existe esa ejecución |
| `ABORTED` | 409 | la fuente ya se está actualizando |
| `FAILED_PRECONDITION` | 503 `source_paused` | fuente en pausa por el circuit breaker, con `Retry-After` |
| `UNAVAILABLE` o sin conexión | 503 `ingestion_unavailable` | el servicio de ingesta está caído |
| `DEADLINE_EXCEEDED` | 504 | conectado, pero no ha contestado a tiempo |

**Progreso en directo.** `GET /etl/{source}/runs/{id}/events` abre `WatchRun` y reenvía cada mensaje al
navegador como evento del servidor (SSE). En Administración, Fuentes, al pulsar «Actualizar ahora» sale una barra
con el paso en el que va (descargando, guardando, acabada) y cuántos datos lleva. nginx no guarda esos eventos
en búfer, para que lleguen al momento.

**Si se cae el servicio de ingesta,** la web sigue funcionando con lo guardado. `/history` y `/results` se piden
por gRPC, pero si el servicio no está (o no contesta a tiempo) la API hace la misma lectura directamente en
MongoDB, con el mismo código (`ingestion/reads.py`), así que la respuesta es igual. La cabecera `X-Served-By` dice
quién ha contestado: `ingestion` o `mongodb`. Con el servicio caído tardan 1 s más, lo que se espera a la conexión.
El respaldo es solo para eso: un secreto mal puesto da error, no se tapa. Lo que sí deja de ir es
«Actualizar ahora» y `/runs/{id}` (503). `/health` lo dice en `ingestion.status` (`unavailable`) y pone el
estado general en `degraded`. Ver el escenario de fallo, más abajo.

## El tiempo: Open-Meteo

Datos reales, sin clave. El servicio `etl` los actualiza cada hora (`ETL_MINUTES`); si falla, prueba a los 5 minutos.

1. **Extraer:** una petición para las 12 estaciones, con 45 días pasados y 11 de previsión (hoy incluido).
2. **Transformar:** nombres y unidades de nuestro formato. Un valor que falta o no es creíble queda vacío.
3. **Cargar:** crea o actualiza por estación, día y tipo, así que repetirlo no duplica. Luego borra los datos de
   ejemplo del tiempo y vacía la caché.

Si Open-Meteo falla, se conservan los últimos datos buenos y el error queda en el historial. Endpoints:
`/etl/meteo/run`, `/results` y `/history`.

**Límites.** Son cálculos de un modelo, no medidas de las estaciones, y tampoco los días pasados. Se piden a media
altura entre la base y la cima. El espesor puede no coincidir con el parte, y no cuenta la nieve artificial.
Open-Meteo es gratis para uso no comercial y hay que citarlo; la web lo hace.

## Las pistas: LiftRadar

Datos reales, sin clave, sacados de los partes de las propias estaciones ([liftradar.eu](https://liftradar.eu/api)).
El servicio `etl` los lee cada hora (`ETL_MINUTES`), como el tiempo. LiftRadar los renueva unas tres veces al día
(hacia las 8:20, 9:40 y 13:40) y pide no leerlos más de una vez por hora.

1. **Extraer:** una petición a `json/index.json`, que trae todas las estaciones de Europa.
2. **Transformar:** de las nuestras (mismos ids), abierta (`open`), cerrada (`closed`) o sin parte (`no_report`, que
   guardamos como "no se sabe", no como 0); remontes y pistas abiertos y totales, el %, los km y el peligro de aludes
   (1 a 5). Un número que falta o no es creíble queda vacío. Una estación que no viene, o sin hora, no se guarda.
3. **Cargar:** crea o actualiza por estación y hora de lectura (`checked_at` de LiftRadar), así que leer el mismo
   parte dos veces no duplica. Luego borra los datos de ejemplo de pistas y vacía la caché.

Endpoints: `/etl/pistas/run`, `/results` y `/history`.

**Límites.** Los km abiertos son a menudo una estimación de LiftRadar con el largo de las pistas en el mapa. Las
estaciones de Aragón no tienen boletín de aludes. Los datos son CC BY 4.0: hay que citar "LiftRadar (liftradar.eu)"
y las webs de cada parte (`credits`), y la web lo hace.

## El tráfico: DGT y Servei Català de Trànsit

Datos reales, sin clave, cada 15 minutos. Son **dos ETL**, porque el tráfico de Cataluña no lo lleva la DGT:

| Fuente | Formato | Qué se guarda |
|---|---|---|
| DGT | DATEX II, XML de unos 4 MB | Incidencias de Aragón y las pocas de Cataluña que da |
| SCT | GML, XML de unos 140 KB | Incidencias de Cataluña |

1. **Extraer:** descarga el XML entero de cada una.
2. **Transformar:** las dos pasan al mismo formato (`backend/app/etl/trafico.py`): carretera, km, tipo (corte,
   nieve, accidente, retención, obras u otros), gravedad de 1 a 5, punto y estaciones a menos de 40 km. La DGT da
   varias filas por incidencia (una nevada trae cadenas, prohibido camiones y velocidad limitada): se juntan en una.
3. **Cargar:** crea o actualiza por fuente y número de incidencia. **Histórico:** las que ya no salen se marcan como
   acabadas (`active: false`, `ended_at`), no se borran; se borran solas a los 90 días. Si la descarga falla, no se
   cierra ninguna.

Dónde se ve:

- **Estación, Cómo llegar:** las incidencias a menos de 40 km del acceso. Arriba, cortes y nieve; el resto, plegado.
- **Mi ruta:** las que hay a menos de 1 km del camino, con el km de la ruta en que te las encuentras. La ruta no se
  desvía: solo avisa. Sin ruta real (OSRM caído) no se puede revisar el camino, y lo dice.
- **Mapa:** la casilla «Ver tráfico». **Hoy:** en cada favorita, si hay cortes o nieve en sus accesos.
- Si la DGT y el SCT dan la misma incidencia, o la DGT la da en los dos sentidos (N-330a y N-330b), sale una vez.

| Endpoint | Qué hace |
|---|---|
| `GET /analytics/resorts/{id}/access` | Avisos en los accesos de una estación |
| `GET /analytics/traffic` | Todas las activas, para el mapa (`important=true`: solo cortes y nieve) |
| `GET /analytics/snow-vs-traffic` | Por día, nieve caída e incidencias de nieve o corte: cruza meteo y tráfico |
| `POST /analytics/route` | La ruta trae `traffic`, los avisos del camino |
| `POST /etl/dgt/run`, `POST /etl/sct/run` | Lanzar ahora (administradores, 202); también `results` y `history` |

**Límites.** Solo Aragón y Cataluña: dentro de Andorra no hay datos abiertos, y saliendo de otra comunidad el
primer tramo no tiene avisos. Es el estado de ahora, no el de cuando llegues. Las incidencias de la DGT pueden durar
meses (obras, desprendimientos): la web dice desde cuándo. El SCT da los textos en catalán y se dejan así.

## Los carburantes: el Ministerio

Datos reales y oficiales, sin clave: el Ministerio para la Transición Ecológica publica los precios que cada
gasolinera de España está obligada a comunicar
([API REST](https://energia.serviciosmin.gob.es/ServiciosRestCarburantes/PreciosCarburantes/help)). La dirección
antigua (`sedeaplicaciones.minetur.gob.es`) ya no funciona: da 503.
El servicio `etl` los lee cada 6 horas: los precios cambian a lo largo del día.

1. **Extraer:** una petición por comunidad, Aragón (`FiltroCCAA/02`) y Cataluña (`FiltroCCAA/09`), que es por
   donde se va a las estaciones. Unas 1.900 gasolineras. Si la lista de ahora viene vacía (al Ministerio le pasa),
   se piden los precios de ayer del histórico (`EstacionesTerrestresHist`), con su fecha.
2. **Transformar:** el Ministerio da los números como texto con coma (`"1,459"`) y vacío si no lo vende. Se guardan
   el diésel (gasóleo A), la gasolina 95 y la 98, la marca, el pueblo, la comunidad y el punto. Un precio fuera de
   0,50 a 4 €/l queda vacío; una gasolinera sin ningún precio o sin coordenadas no se guarda.
3. **Cargar:** un documento por gasolinera y día (la fecha de la lista), así que leerla varias veces el mismo día
   deja el último precio, y cada día nuevo suma uno: de ahí sale la evolución de 30 días. Se borra lo de hace más
   de 45 días y los datos de ejemplo de gasolineras.

Con datos, la web enseña sola las gasolineras del camino, la página **Carburantes** y el
diésel medio en Comparar. **Límites.** Andorra no está: se usan las gasolineras españolas antes de la frontera. El
servicio del Ministerio a veces no contesta: entonces se reintenta y la web sigue con los últimos precios. La web
siempre enseña el último día guardado, y avisa si tiene más de 48 horas.

## Los puntos de recarga: la DGT

El catálogo oficial de puntos de recarga eléctrica de España, que publican la DGT y el Ministerio para la
Transición Ecológica en el Punto de Acceso Nacional, en DATEX II v3, sin clave y con licencia CC-BY
([XML](https://nap.dgt.es/datex2/v3/miterd/EnergyInfrastructureTablePublication/electrolineras.xml)). El servicio
`etl` lo lee una vez al día: cambia poco.

1. **Extraer:** un XML de unos 85 MB con unos 12.000 sitios de toda España (1-2 s de descarga).
2. **Transformar:** se lee por partes (`iterparse`) y se suelta cada sitio al acabarlo: en árbol ocuparía más de
   1 GB, así se queda en unos 140 MB y 3 s. Solo se guardan Aragón y Cataluña (unos 2.800). De cada sitio: nombre,
   dirección, pueblo, provincia, operador, punto en el mapa, horario, cuántos puntos tiene, la potencia del mejor
   (`max_kw`) y los conectores en palabras (Tipo 2, CCS, CHAdeMO, Schuko...). Sin coordenadas creíbles, no se guarda.
3. **Cargar:** un documento por sitio (`site_id`), así que leerlo otra vez no duplica nada. Lo que deja de salir en
   el catálogo se borra, pero solo si la descarga ha ido bien; un XML sin ningún sitio cuenta como fallo.

**Límites.** No trae precios ni si el cargador está libre o averiado ahora. Andorra no está. La web de pruebas de la
DGT marca este XML como «A EXTINGUIR 01/01/2027»: si se cambia de dirección, basta con poner la nueva en
`CHARGING_URL`.

## Falta: la gente que hay en cada estación

La web solo enseña **datos reales**. De cuánta gente hay no existen datos abiertos, así que esa parte no sale;
aparecería sola si su fuente guardara datos (`available` en `/analytics/overview`). Mientras tanto, **Planificar**
puntúa los días laborables como más tranquilos.

Para ver la web completa con datos inventados, pon `LOAD_DEMO_DATA=true` en `.env`; la web avisa de cuáles son.
Para quitarlos, vuelve a `false`, ejecuta `docker compose up -d` y luego:

```powershell
docker compose exec api python -m app.demo --clear
```

Para conectar otra fuente:

1. Crea `backend/app/etl/<fuente>.py` con su `extract` y su `transform`, que devuelve documentos con los campos de
   `backend/app/db.py`, y un `SOURCE` con su colección, los campos que identifican cada documento y cada cuántos
   minutos se actualiza.
2. Añádela a `SOURCES` en `backend/app/etl/__init__.py`.

Los endpoints, la actualización automática, el historial y el borrado de sus datos de ejemplo ya funcionan para
cualquier fuente de esa lista. En la web, añádela a la pestaña Fuentes (`FEEDS` en `Admin.jsx`).

## Ejemplos de la API

```bash
curl -X POST http://localhost:8000/auth/register -H "Content-Type: application/json" \
  -d '{"email":"ana@example.com","password":"una-clave-larga","name":"Ana"}'

curl -X POST http://localhost:8000/auth/login -H "Content-Type: application/json" \
  -d '{"email":"ana@example.com","password":"una-clave-larga"}'

curl "http://localhost:8000/analytics/resorts/cerler/best-day?days=7"

curl -X PUT http://localhost:8000/users/USER_ID -H "Authorization: Bearer ACCESS_TOKEN" \
  -H "Content-Type: application/json" -d '{"favorites":["cerler","grandvalira"]}'
```

| Endpoint analítico | Cruza |
|---|---|
| `/analytics/overview` | pistas, meteo, afluencia |
| `/analytics/resorts/{id}/conditions` | pistas, meteo, afluencia |
| `/analytics/resorts/{id}/best-day` | meteo, pistas, calendario |
| `/analytics/snow-vs-open-slopes` | meteo, pistas |
| `/analytics/crowds-vs-snow` | afluencia, meteo |
| `/analytics/regions/compare` | pistas, meteo, afluencia |
| `/analytics/plan` | meteo, pistas, afluencia, distancia por carretera |
| `/analytics/route` (POST) | carburantes o recarga, tráfico, posición, pistas, meteo, afluencia |
| `/analytics/fuel/on-the-way` | carburantes o recarga, posición |
| `/analytics/fuel/stations` | solo carburantes (para el mapa) |
| `/analytics/chargers` | solo recarga (para el mapa) |

## Tests

```powershell
docker compose run --rm --build tests
```

Usan una base de datos aparte (`pyrenees_test`).

**Integración continua:** en cada push y pull request, GitHub Actions (`.github/workflows/tests.yml`) pasa estos
tests con el mismo comando, con MongoDB de 3 nodos y Redis reales, y comprueba que la web compila.

## Logs: Loki y Grafana

La API, los ETL y Locust escriben sus logs en JSON, una línea por suceso. Alloy los recoge de los contenedores, Loki
los guarda 7 días y Grafana (http://localhost:3001) los enseña en tres paneles, enlazados entre sí:

| Panel | Qué se ve |
|---|---|
| Pyrenees Snow: usuarios y páginas | Quién entra y en qué páginas, estaciones más consultadas, inicios de sesión y uso de la API por usuario. Se filtra por email |
| Pyrenees Snow: API | Peticiones por código, latencia por ruta, resultado de los ETL, errores y todos los logs. Se filtra por `request_id` |
| Pyrenees Snow: prueba de carga | Usuarios simulados, peticiones por segundo, mediana y p95 de cada prueba, en directo. Se filtra por prueba |

- **Páginas vistas.** Al abrir una página, la web avisa a `POST /views` y queda una línea `page_view` con la página y
  el email de quien tiene la sesión iniciada. Sin cuenta solo queda un número al azar que dura lo que la pestaña.
- **Peticiones.** Cada una deja una línea `request` con `request_id`, ruta, código, duración, usuario y rol.
- **Prueba de carga.** Locust manda el nombre de la prueba en la cabecera `X-Load-Test` (por ejemplo,
  `web-50-usuarios`). Así sus peticiones salen en su panel y no ensucian los otros dos.
- **Datos personales.** Los emails solo están en estos logs, que se borran a los 7 días y solo ve quien tiene la clave
  de Grafana. Las contraseñas y los tokens no se escriben nunca (`logs.py`).

## Prueba de carga

Todo está en `loadtest/locustfile.py` y se lanza desde la web de Locust:

```powershell
docker compose --profile load up -d locust
```

Abre http://localhost:8089, pon el número de usuarios (10 y 50), cuántos entran por segundo (10) y, en Advanced
options, la duración (60s). En Custom parameters se elige qué se mide: `web` o `grpc`. Las gráficas y la tabla de resultados
salen ahí mismo, y se descargan en la pestaña Download Data. En Grafana se ve lo mismo medido desde la API, en
«Pyrenees Snow: prueba de carga». Para cerrar Locust: `docker compose --profile load stop locust`.

Sin la web, desde el terminal:

```powershell
docker compose --profile load run --rm locust --headless -u 50 -r 10 -t 60s --only-summary
```

Para medir sin caché, pon `CACHE_ENABLED=false` en `.env`, ejecuta `docker compose up -d api` y repite.

Para guardar los resultados, añade `--csv resultados/<nombre>`: quedan en `loadtest/resultados/`.

**Con y sin gRPC.** Para medir lo que cuesta el salto de gRPC, la prueba `grpc` pide la misma lectura,
`/etl/{fuente}/history?limit=1`, de las dos maneras: con gRPC (API → servicio de ingesta → MongoDB) y sin él
(API → MongoDB). Necesita el administrador del `.env` y alguna fuente ya actualizada:

```powershell
docker compose --profile load run --rm locust --headless --prueba grpc -u 10 -r 10 -t 25s --only-summary --csv resultados/con-grpc-10
```

Para medir sin gRPC, pon `INGESTION_READS=false` en `.env`, ejecuta `docker compose up -d api` y repite con
`--csv resultados/sin-grpc-10`. Luego vuelve a ponerlo a `true`.

Resultado (21 de diciembre de 2026, 10 usuarios, dos pasadas de 25 s de cada tipo en orden inverso, unas 450
lecturas por pasada, 0 % de errores). En `loadtest/resultados/` está la segunda:

| Lectura | Mediana | Media | p95 |
|---|---|---|---|
| Con gRPC | 8 y 8 ms | 10,0 y 8,8 ms | 17 y 14 ms |
| Sin gRPC | 6 y 6 ms | 6,6 y 7,3 ms | 9 y 13 ms |

El salto de gRPC cuesta unos 2 ms en la mediana. El p95 varía más de una pasada a otra (entre 1 y 8 ms más con
gRPC). Es poco para lo que da a cambio: la ingesta se puede parar, desplegar o escalar por separado.

**Resultados de la caché** (20 de diciembre de 2026, en un portátil con Docker Desktop, 60 s cada pasada, 0 % de errores en
todas). Cada usuario consulta `overview`, `regions/compare` y `snow-vs-open-slopes` (3:2:1), con 0,3 a 0,7 s
entre una petición y la siguiente. Latencias en ms, de todas las peticiones juntas:

| Caché | Usuarios | Peticiones/s | Mediana | p95 | Errores |
|---|---|---|---|---|---|
| No | 10 | 19,7 | 11 | 17 | 0 % |
| Sí | 10 | 20,2 | 4 | 6 | 0 % |
| No | 50 | 94,5 | 12 | 31 | 0 % |
| Sí | 50 | 97,0 | 3 | 9 | 0 % |

El más lento sin caché es `/analytics/overview` (con 50 usuarios: mediana 15 ms, p95 29 ms), que cruza pistas,
tiempo y gente de las 12 estaciones. Con la caché de Redis (60 s) baja a 3 y 5 ms. Las peticiones por segundo
casi no cambian porque las marca el ritmo de los usuarios simulados, no la API: con estas cargas no se satura.

## Escenario de fallo para la demo

**Se cae el servicio de ingesta (gRPC).** Abre Administración > Estado y páralo:

```powershell
docker compose stop etl
```

Todo lo guardado se sigue viendo (mapa, estaciones, carburantes, historial de ejecuciones). En Estado, la
ingesta sale como no disponible y el estado general, `degraded`. «Actualizar ahora» da 503 al momento, con el
mensaje de que el servicio no está disponible. Para recuperarlo:

```powershell
docker compose start etl
```

**Se cae una fuente.** Con la DGT inaccesible, su ETL falla y lo apunta; la web sigue enseñando las últimas
incidencias, con su hora, y en Administración, Fuentes y Estado sale en rojo. Para probarlo, pon
`DGT_URL=https://nap.dgt.es/no-existe.xml` en `.env`, ejecuta `docker compose up -d etl api` y pulsa
«Actualizar ahora» en la DGT. Para volver, quita esa línea y repite el comando.

**Se cae un nodo de MongoDB.**

Abre Administración > Estado y apaga el nodo principal:

```powershell
docker compose kill mongo1
```

La web sigue funcionando y en unos segundos hay otro principal. Para recuperarlo:

```powershell
docker compose start mongo1
```
