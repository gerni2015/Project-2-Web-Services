FROM python:3.13-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
# Si un antivirus o una red de empresa firma el HTTPS, su certificado publico va
# en certs/*.crt. Solo se usa en este paso: no queda en la imagen. Ver README.
RUN --mount=type=bind,source=certs,target=/certs \
    cat /etc/ssl/certs/ca-certificates.crt $(find /certs -name '*.crt') > /tmp/ca.pem \
    && pip install --no-cache-dir --cert /tmp/ca.pem -r requirements.txt \
    && rm /tmp/ca.pem
COPY proto ./proto
# El codigo de gRPC se genera aqui, a partir del contrato: no se edita a mano ni se sube a git.
RUN mkdir gen && python -m grpc_tools.protoc -I proto --python_out=gen --grpc_python_out=gen ingestion/v1/ingestion.proto
ENV PYTHONPATH=/srv/gen
COPY app ./app
COPY tests ./tests
RUN useradd --create-home app
USER app
CMD ["sh", "-c", "python -m app.bootstrap && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --no-access-log"]
