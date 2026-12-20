# Pyrenees Snow

Estado de las estaciones de esquí de Aragón, Catalunya y Andorra: pistas, nieve, gente, qué día ir y
cuánto cuesta el viaje y dónde repostar. Proyecto 2 de Computación Distribuida, Universitat de Lleida, 2026-27.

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
backend/app/    FastAPI
  routers/      auth, users, analytics, etl, admin (y /health)
  analytics.py  consultas que cruzan colecciones
  scoring.py    fórmulas: semáforo, nota del día, planificador, correlación
  route.py      elección de la parada para repostar (fórmulas)
  routing.py    rutas por carretera, con OSRM; las de las ciudades, guardadas en routes.json
  trips.py      carburantes, ruta y planificador (consultas)
  security.py   claves (argon2), JWT y permisos
  cache.py      Redis: caché y límite de peticiones
  usage.py      request_id, log de cada petición y estadísticas de uso
  etl/          trae los datos de las fuentes y los guarda: lo común en __init__.py,
                y un archivo por fuente (meteo.py, pistas.py)
  external.py   llamadas a APIs externas: tiempo límite, reintento y certificado
  demo.py       datos de ejemplo
  db.py         conexión, índices y formato de cada colección
backend/tests/  83 tests contra MongoDB y Redis reales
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
| Mapa | Estaciones y gasolineras, con filtros |
| Mi ruta | Desde tu ubicación o una ciudad: coste, dónde repostar y cómo está la estación |
| Planificar | Las 3 mejores opciones según nieve, gente o precio |
| Carburantes | Gasolineras del camino, la más barata y evolución de 30 días |
| Comparar | Aragón, Catalunya y Andorra |
| Estación | Resumen, plano de pistas, tiempo y cómo llegar |

**Dónde repostar** (`choose_stop` en `route.py`): si con lo que queda en el depósito se va y se vuelve sin tocar
la reserva (10 %), no hay que parar. Si no, entre las gasolineras a las que se llega gana la más barata
contando el combustible que cuesta desviarse.

**Ubicación.** El navegador pide permiso. Se redondea a unos 100 m, se envía en el cuerpo de un POST y no se
guarda ni sale en los logs. Fuera de `localhost`, los navegadores solo la dan con HTTPS.

**Rutas por carretera.** Salen de OSRM, con las carreteras de OpenStreetMap y sin clave. Las 72 rutas de las ciudades
a las estaciones están guardadas en `routes.json` y funcionan sin internet. A OSRM solo se le pregunta al salir
de tu ubicación o al pasar por una gasolinera: 5 s de espera, 1 reintento y, si falla, línea recta con aviso.
Es un servidor de demostración, sin garantías: para uso real habría que montar uno propio (`ROUTING_URL`).

**Mapas.** El fondo es de OpenStreetMap y el plano de pistas, de OpenSnowMap. Los descarga el navegador de quien
mira la web y hay que mantener los créditos. Sin internet, los puntos se ven pero el fondo no.

## El tiempo: Open-Meteo

Datos reales, sin clave. El servicio `etl` los actualiza cada hora (`ETL_MINUTES`); si falla, prueba a los 5 minutos.

1. **Extraer:** una petición para las 12 estaciones, con 45 días pasados y 11 de previsión (hoy incluido).
2. **Transformar:** nombres y unidades de nuestro formato. Un valor que falta o no es creíble queda vacío.
3. **Cargar:** crea o actualiza por estación, día y tipo, así que repetirlo no duplica. Luego borra los datos de
   ejemplo del tiempo y vacía la caché.

Si Open-Meteo falla, se conservan los últimos datos buenos y el error queda en el historial.

| Endpoint (solo administradores) | Qué hace |
|---|---|
| `POST /etl/meteo/run` | Actualiza ahora. 409 si ya está en marcha, 502 si la fuente falla |
| `GET /etl/meteo/results` | Los datos guardados |
| `GET /etl/meteo/history` | Las ejecuciones, con su duración y su error |

También está en la web, en Administración, Fuentes. `/health` dice cuándo se actualizó por última vez.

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

| Endpoint (solo administradores) | Qué hace |
|---|---|
| `POST /etl/pistas/run` | Actualiza ahora. 409 si ya está en marcha, 502 si la fuente falla |
| `GET /etl/pistas/results` | Los datos guardados |
| `GET /etl/pistas/history` | Las ejecuciones, con su duración y su error |

**Límites.** Los km abiertos son a menudo una estimación de LiftRadar con el largo de las pistas en el mapa. Las
estaciones de Aragón no tienen boletín de aludes. Los datos son CC BY 4.0: hay que citar "LiftRadar (liftradar.eu)"
y las webs de cada parte (`credits`), y la web lo hace.

## Falta: las demás fuentes de datos

La web solo enseña **datos reales**. De gente y carburantes todavía no hay, así que esas partes no salen;
aparecen solas cuando su fuente guarda datos (`available` en `/analytics/overview`). Mientras tanto:

- **Planificar**, sin precios, puntúa la cercanía.
- **Mi ruta** da kilómetros, tiempo y litros, sin euros ni gasolineras. **Carburantes** no sale en el menú.

Para ver la web completa con datos inventados, pon `LOAD_DEMO_DATA=true` en `.env`; la web avisa de cuáles son.
Para quitarlos, vuelve a `false`, ejecuta `docker compose up -d` y luego:

```powershell
docker compose exec api python -m app.demo --clear
```

Para conectar otra fuente:

1. Crea su archivo en `backend/app/etl/` (como `pistas.py`) con su `extract` y su `transform`, que devuelve
   documentos con los campos de `backend/app/db.py`.
2. Añádela a `SOURCES` en `backend/app/etl/__init__.py`, con su colección y los campos que identifican cada documento.

Los endpoints, la actualización automática, el historial y el borrado de sus datos de ejemplo ya funcionan para
cualquier fuente de esa lista. En la web, hay que añadirla a `FEEDS` en la pestaña Fuentes (`Admin.jsx`).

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
| `/analytics/trip-cost` | carburantes, pistas, posición |
| `/analytics/plan` | meteo, pistas, afluencia, carburantes, distancia |
| `/analytics/route` (POST) | carburantes, posición, pistas, meteo, afluencia |
| `/analytics/fuel/on-the-way` | carburantes, posición |
| `/analytics/fuel/stations` | solo carburantes (para el mapa) |

## Tests

```powershell
docker compose run --rm --build tests
```

Usan una base de datos aparte (`pyrenees_test`).

## Prueba de carga

10 y 50 usuarios durante 60 segundos:

```powershell
docker compose --profile load run --rm locust -u 10 -r 10 -t 60s --only-summary
```
```powershell
docker compose --profile load run --rm locust -u 50 -r 10 -t 60s --only-summary
```

Para medir sin caché, pon `CACHE_ENABLED=false` en `.env`, ejecuta `docker compose up -d api` y repite.

## Escenario de fallo para la demo

Abre Administración > Estado y apaga el nodo principal:

```powershell
docker compose kill mongo1
```

La web sigue funcionando y en unos segundos hay otro principal. Para recuperarlo:

```powershell
docker compose start mongo1
```
