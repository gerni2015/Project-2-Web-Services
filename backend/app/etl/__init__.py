"""ETL: trae los datos de cada fuente, los convierte a nuestro formato y los guarda en MongoDB.

Un archivo por fuente, todos con la misma forma: `extract` pide los datos y `transform` los
convierte en documentos como los de `db.py`. Lo comun (guardar, ejecutar, programar) esta en comun.py.

    meteo   Open-Meteo: nieve y tiempo de cada estacion, cada hora
    dgt     DGT: incidencias de trafico en Aragon (y las pocas de Cataluna), cada 15 minutos
    sct     Servei Catala de Transit: incidencias en Cataluna, cada 15 minutos

El servicio `etl` de Docker ejecuta `python -m app.etl`, que las va actualizando.
"""
from . import dgt, meteo, sct
from .comun import SOURCES, Source, last_runs, load, run, schedule, wait_seconds
from .meteo import WEATHER, extract_weather, transform_weather

SOURCES.update({"meteo": meteo.SOURCE, "dgt": dgt.SOURCE, "sct": sct.SOURCE})

__all__ = ["SOURCES", "WEATHER", "Source", "extract_weather", "last_runs", "load", "run", "schedule",
           "transform_weather", "wait_seconds"]
