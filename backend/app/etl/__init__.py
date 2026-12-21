"""ETL: trae los datos de cada fuente, los convierte a nuestro formato y los guarda en MongoDB.

Un archivo por fuente, todos con la misma forma: `extract` pide los datos y `transform` los
convierte en documentos como los de `db.py`. Lo comun (guardar, ejecutar, programar) esta en comun.py.

    meteo   Open-Meteo: nieve y tiempo de cada estacion, cada hora
    pistas  LiftRadar: estado de pistas, remontes y aludes, cada hora (piden no leerlo mas)
    dgt     DGT: incidencias de trafico en Aragon (y las pocas de Cataluna), cada 15 minutos
    sct     Servei Catala de Transit: incidencias en Cataluna, cada 15 minutos
    carburantes  Ministerio: precios de las gasolineras de Aragon y Cataluna, cada 6 horas
    recarga DGT y MITERD: puntos de recarga electrica de Aragon y Cataluna, una vez al dia

El servicio `etl` de Docker ejecuta `python -m app.etl`, que las va actualizando.
"""
from . import carburantes, dgt, meteo, pistas, recarga, sct
from .comun import SOURCES, Source, due, execute, last_runs, load, run, schedule, start, wait_seconds
from .meteo import WEATHER, extract_weather, transform_weather
from .pistas import extract_slopes, transform_slopes

SOURCES.update({"meteo": meteo.SOURCE, "pistas": pistas.SOURCE, "dgt": dgt.SOURCE, "sct": sct.SOURCE,
                "carburantes": carburantes.SOURCE, "recarga": recarga.SOURCE})

__all__ = ["SOURCES", "WEATHER", "Source", "due", "execute", "extract_slopes", "extract_weather", "last_runs", "load",
           "run", "schedule", "start", "transform_slopes", "transform_weather", "wait_seconds"]
