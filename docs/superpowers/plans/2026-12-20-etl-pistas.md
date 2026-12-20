# ETL de pistas (LiftRadar) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Llenar `resort_status` con datos reales de LiftRadar, cada hora, y enseñarlos en la web.

**Architecture:** Nueva fuente `pistas` en `SOURCES` de `backend/app/etl.py`, con su `extract` (una petición a
`index.json`) y su `transform` (documentos del contrato de `db.py` más 3 campos nuevos). El resto (endpoints,
programador, historial, borrado de los de ejemplo) ya es genérico. La web añade la fuente a Administración y los
campos nuevos a la ficha de la estación.

**Tech Stack:** FastAPI, PyMongo async, httpx, pytest (contra MongoDB y Redis reales, en Docker), React + Vite.

**Spec:** `docs/superpowers/specs/2026-12-20-etl-pistas-design.md`

## Global Constraints

- Fuente: `https://liftradar.eu/json/index.json`, sin clave. Como mucho una lectura por hora (`ETL_MINUTES`, mínimo 15, por defecto 60).
- Crédito obligatorio en la web: "LiftRadar (liftradar.eu)", CC BY 4.0, y las fuentes de cada parte con `attribution_required` true o null.
- User-Agent con el nombre de la app, sin datos personales.
- Los tests no salen a internet (transporte simulado, como `test_etl.py`).
- Textos de la web y comentarios en español, con el mismo tono que el resto.
- Tests: `docker compose run --rm --build tests`.

## Review Focus

- Una estación nuestra que no viene en el índice: no se guarda nada de ella y las demás sí (test en Task 1).
- `no_report`: `is_open`, `slopes_open`, `lifts_open` y el % quedan en None, no en 0 (test en Task 1).
- Números raros (abiertas > totales, negativos, aludes 7): quedan en None, el resto del documento se guarda (test en Task 1).
- Dos lecturas seguidas con el mismo `checked_at`: un solo documento (test en Task 1).
- LiftRadar devuelve 404 con HTML o un índice sin `resorts`: 502 y se conservan los datos anteriores (test en Task 1).

---

### Task 1: Fuente `pistas` en el ETL

**Files:**
- Modify: `backend/app/config.py` (añadir `slopes_url: str = "https://liftradar.eu/json/index.json"`)
- Modify: `backend/app/external.py` (User-Agent `"pyrenees-snow/1.0 (proyecto universitario, UdL)"`)
- Modify: `backend/app/etl.py`
- Modify: `backend/app/db.py` (docstring del contrato: `slopes_open_km, slopes_total_km, avalanche_level (1-5), credits (urls)`)
- Test: `backend/tests/test_etl_pistas.py` (nuevo); `backend/tests/test_etl.py` solo si hay que compartir el fixture

**Interfaces:**
- Produces: `extract_slopes() -> list[dict]` (las entradas de `resorts[]` del índice);
  `transform_slopes(raw: list[dict], day0: date, now: datetime) -> list[dict]`;
  `SOURCES["pistas"] = Source("resort_status", ("resort_id", "measured_at"), extract_slopes, transform_slopes)`.
- Cada documento: `resort_id, measured_at (UTC), is_open, lifts_open, lifts_total, slopes_open, slopes_total,
  slopes_open_pct (1 decimal), slopes_open_km, slopes_total_km, avalanche_level, credits, updated_at`.

Reglas del `transform`:
- Solo nuestras estaciones (`RESORT_IDS`), buscadas por `id`. Sin `checked_at` válido, la estación se salta.
- `measured_at` = `datetime.fromisoformat(checked_at).astimezone(UTC)`.
- `status`: `open` → True, `closed` → False, cualquier otro → None. Con None, los `*_open`, el % y `slopes_open_km` quedan None.
- Totales y abiertas: enteros de 0 a 1000; si abiertas > totales, abiertas = None. km: 0 a 1000, 1 decimal. Aludes: entero 1 a 5.
- `slopes_open_pct` = `round(100 * open / total, 1)` si los dos son válidos y `total > 0`.
- `credits`: las `url` de `source_details.conditions` con `attribution_required` distinto de `False`.
- `extract_slopes` comprueba que `resorts` sea una lista; si no, `ValueError("LiftRadar no ha devuelto la lista de estaciones")`.

- [ ] **Step 1: Escribir los tests que fallan**, en `test_etl_pistas.py`, con un fixture `liftradar` como el de `meteo`
  (respuestas en cola, transporte simulado) y un `entry(id, **changes)` que construye una entrada del índice:

```python
def test_saves_our_resorts_and_replaces_the_examples(api, mongo, admin, liftradar):
    mongo.resort_status.insert_one({"resort_id": "cerler", "measured_at": datetime.now(UTC), "is_open": False, "demo": True})
    run = api.post("/etl/pistas/run", headers=bearer(admin)).json()
    assert (run["status"], run["saved"]) == ("ok", 12)          # las de fuera (hintertux) no se guardan
    doc = mongo.resort_status.find_one({"resort_id": "baqueira-beret"})
    assert (doc["is_open"], doc["slopes_open"], doc["slopes_total"], doc["slopes_open_pct"]) == (True, 36, 133, 27.1)
    assert (doc["slopes_open_km"], doc["avalanche_level"], doc["credits"]) == (53.4, 2, ["https://www.baqueira.es/"])
    assert mongo.resort_status.count_documents({"demo": True}) == 0
    assert api.get("/analytics/resorts/baqueira-beret/conditions").json()["slopes"]["slopes_open"] == 36

def test_same_report_twice_is_one_document(api, mongo, admin, liftradar): ...   # 2 runs -> 12 documentos
def test_no_report_is_unknown_not_zero(): ...        # transform_slopes: is_open, slopes_open, lifts_open, pct = None
def test_odd_numbers_are_empty(): ...                # open 50 > total 20 -> None; avalanche 7 -> None; total -3 -> None
def test_a_missing_resort_is_skipped(): ...          # índice sin "cerler" -> 11 documentos, ninguno de cerler
@pytest.mark.parametrize("bad", [[httpx.Response(404, text="<html>")], [httpx.Response(200, json={"x": 1})],
                                 [httpx.Response(200, json={"resorts": []})]])
def test_a_failure_keeps_the_previous_data(api, mongo, admin, liftradar, bad): ...  # 502, siguen 12, historial con error
```

- [ ] **Step 2: Ejecutar y ver que fallan.** `docker compose run --rm --build tests pytest tests/test_etl_pistas.py -q`. Esperado: 400 en `/etl/pistas/run` (fuente desconocida) y `AttributeError` en `transform_slopes`.
- [ ] **Step 3: Implementar** `extract_slopes`, `transform_slopes`, la línea de `SOURCES`, `slopes_url`, el User-Agent y el contrato en `db.py`. Actualizar el docstring de `etl.py` ("dos fuentes").
- [ ] **Step 4: Ejecutar toda la suite.** `docker compose run --rm --build tests`. Esperado: todos pasan (los 71 de antes más los nuevos).
- [ ] **Step 5: Commit** `git commit -m "ETL de pistas con LiftRadar"` con los ficheros de arriba.

### Task 2: La API enseña los campos nuevos

**Files:**
- Modify: `backend/app/analytics.py:110` (añadir `slopes_open_km`, `slopes_total_km`, `avalanche_level`, `credits` al `pick` de `slopes`)
- Modify: `backend/app/routers/analytics.py:67` (el ejemplo de respuesta, con esos campos)
- Test: `backend/tests/test_analytics.py`

- [ ] **Step 1: Test que falla:** `test_conditions_show_km_and_avalanche` inserta `status()` con `slopes_open_km=12.5, avalanche_level=3, credits=["https://x"]` y comprueba que salen en `r["slopes"]`.
- [ ] **Step 2: Ver que falla** (`KeyError`).
- [ ] **Step 3: Añadir los campos al `pick` y al ejemplo.**
- [ ] **Step 4: Toda la suite pasa.**
- [ ] **Step 5: Commit** `"La API enseña km de pistas y peligro de aludes"`.

### Task 3: La web

**Files:**
- Modify: `frontend/src/pages/Admin.jsx` (`Sources`: una sección por fuente, para `[['meteo', 'Open-Meteo'], ['pistas', 'LiftRadar']]`, cada una con su historial y su botón)
- Modify: `frontend/src/pages/Resort.jsx` (`Slopes`: hechos "Km abiertos" `de {slopes_total_km} km` y "Peligro de aludes" `{n} de 5`; y debajo el crédito)
- Modify: `frontend/src/format.js` si hace falta un texto para los niveles de aludes (1 débil, 2 limitado, 3 notable, 4 fuerte, 5 muy fuerte)

Crédito (texto fijo): `Pistas y aludes: <a href="https://liftradar.eu">LiftRadar</a> (CC BY 4.0), con el parte de` + enlaces de `slopes.credits`.

- [ ] **Step 1: Hacer los cambios.**
- [ ] **Step 2: Compilar.** `docker compose build frontend`. Esperado: sin errores.
- [ ] **Step 3: Comprobar en la web** (`docker compose up -d --build`, actualizar pistas en Administración, Fuentes, y abrir la ficha de Baqueira): la ejecución sale en el historial y la pestaña Pistas enseña km, aludes y crédito.
- [ ] **Step 4: Commit** `"La web enseña la fuente de pistas"`.

### Task 4: README

**Files:** Modify: `README.md`

- [ ] **Step 1:** Sección "Pistas: LiftRadar" como la de Open-Meteo (extraer, transformar, cargar, límites, crédito); tabla de endpoints `/etl/pistas/...`; quitar pistas de "Falta"; actualizar `etl.py` en "Cómo está hecho" y el número de tests.
- [ ] **Step 2: Commit** `"README: fuente de pistas"`.
