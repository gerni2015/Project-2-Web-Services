"""Lo que cuesta el salto de gRPC: la misma lectura, /etl/{fuente}/history?limit=1, con y sin el.

    INGESTION_READS=true     API -> gRPC -> servicio de ingesta -> MongoDB
    INGESTION_READS=false    API -> MongoDB

Se lanza una vez con cada valor. Cada usuario simulado crea su cuenta, el administrador (ADMIN_EMAIL y
ADMIN_PASSWORD del .env) la hace administradora y, al acabar, se borra. Instrucciones en el README.
"""
import os
import random
from uuid import uuid4

from locust import HttpUser, between, events, task

SOURCES = ["meteo", "pistas", "dgt", "sct", "carburantes"]
ADMIN: dict = {}  # el administrador entra una sola vez (el login tiene limite por minuto)


def admin_headers(client) -> dict:
    body = {"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]}
    token = client.post("/auth/login", json=body, name="(preparar cuenta)").json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@events.test_start.add_listener
def enter(environment, **_):
    import requests  # viene con Locust

    class Client(requests.Session):
        def request(self, method, url, name=None, **kw):
            return super().request(method, environment.host + url, **kw)

    with Client() as client:
        ADMIN.update(admin_headers(client))


class Admin(HttpUser):
    wait_time = between(0.3, 0.7)

    def on_start(self):
        account = {"email": f"carga-{uuid4().hex}@example.com", "password": uuid4().hex}
        self.client.post("/auth/register", json={**account, "name": "Carga"}, name="(preparar cuenta)")
        tokens = self.client.post("/auth/login", json=account, name="(preparar cuenta)").json()
        self.user_id = tokens["user_id"]
        self.client.put(f"/users/{self.user_id}/role", json={"role": "admin"}, headers=ADMIN,
                        name="(preparar cuenta)")
        self.client.headers["Authorization"] = f"Bearer {tokens['access_token']}"

    def on_stop(self):
        self.client.delete(f"/users/{self.user_id}", name="(preparar cuenta)")

    @task
    def last_run(self):
        # X-Served-By (ingestion o mongodb) sale en el nombre: asi se ve que se ha medido lo que toca
        with self.client.get(f"/etl/{random.choice(SOURCES)}/history?limit=1", name="history", catch_response=True) as r:
            r.request_meta["name"] = f"/etl/{{fuente}}/history?limit=1 ({r.headers.get('X-Served-By')})"
