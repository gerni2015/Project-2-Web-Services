"""Servicio de ingesta (modulo E): los ETL detras de gRPC.

    server.py   el servicio, dentro del contenedor `etl` (contrato en proto/ingestion/v1)
    reads.py    las lecturas de /history y /results: las usa el servicio y, si esta caido, la API
    client.py   lo que usa la API REST para hablarle, con tiempo limite y los errores gRPC pasados a HTTP

El contrato esta en backend/proto/ingestion/v1/ingestion.proto; el codigo se genera al construir la imagen.
"""
SECRET_HEADER = "x-ingestion-secret"  # metadato con el secreto compartido (INGESTION_SECRET)
REQUEST_ID_HEADER = "x-request-id"  # metadato con el request_id, para seguir una peticion en los logs de los dos
