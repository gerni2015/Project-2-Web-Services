"""Prueba de carga contra nuestra propia API (nunca contra las APIs publicas).

Se lanza desde la web de Locust, http://localhost:8089: usuarios, ritmo y que se prueba. Instrucciones en el README.

    web     cada usuario consulta tres endpoints analiticos, como si mirara la web
    grpc    cada usuario lee la ultima ejecucion de un ETL (/etl/{fuente}/history?limit=1), para medir lo que cuesta
            el salto de gRPC: una vez con INGESTION_READS=true y otra con false

Cada usuario simulado crea su cuenta, entra y, al terminar, la borra. En "grpc", el administrador del .env la hace
antes administradora. Todo lo que pide lleva el nombre de la prueba (web-50-usuarios), para verla en Grafana.
"""
import os
import random
from uuid import uuid4

from locust import HttpUser, between, events, task

RESORTS = ["cerler", "baqueira-beret", "grandvalira", "la-molina", "formigal-panticosa"]
SOURCES = ["meteo", "pistas", "dgt", "sct", "carburantes"]
SETUP = "(preparar cuenta)"
ADMIN: dict = {}  # el administrador entra una sola vez por prueba (el login tiene limite por minuto)


@events.init_command_line_parser.add_listener
def options(parser):
    parser.add_argument("--prueba", choices=["web", "grpc"], default="web", help="Qué se prueba: la web o la lectura por gRPC")


@events.test_start.add_listener
def enter_as_admin(environment, **_):
    ADMIN.clear()
    if environment.parsed_options.prueba != "grpc":
        return
    import requests  # viene con Locust
    body = {"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]}
    answer = requests.post(f"{environment.host}/auth/login", json=body, timeout=10)
    answer.raise_for_status()
    ADMIN["Authorization"] = f"Bearer {answer.json()['access_token']}"


class Visitor(HttpUser):
    wait_time = between(0.3, 0.7)

    def on_start(self):
        self.kind = self.environment.parsed_options.prueba
        self.client.headers["X-Load-Test"] = f"{self.kind}-{self.environment.runner.target_user_count}-usuarios"
        account = {"email": f"carga-{uuid4().hex}@example.com", "password": uuid4().hex}
        self.client.post("/auth/register", json={**account, "name": "Carga"}, name=SETUP)
        tokens = self.client.post("/auth/login", json=account, name=SETUP).json()
        self.user_id = tokens["user_id"]
        if self.kind == "grpc":
            self.client.put(f"/users/{self.user_id}/role", json={"role": "admin"}, headers=ADMIN, name=SETUP)
        self.client.headers["Authorization"] = f"Bearer {tokens['access_token']}"

    def on_stop(self):
        self.client.delete(f"/users/{self.user_id}", name=SETUP)

    @task
    def ask(self):
        if self.kind == "grpc":
            return self.last_run()
        random.choices([self.overview, self.compare, self.history], weights=[3, 2, 1])[0]()

    def overview(self):
        self.client.get("/analytics/overview")

    def compare(self):
        self.client.get("/analytics/regions/compare")

    def history(self):
        resort = random.choice(RESORTS)
        self.client.get(f"/analytics/snow-vs-open-slopes?resort_id={resort}", name="/analytics/snow-vs-open-slopes")

    def last_run(self):
        # X-Served-By (ingestion o mongodb) sale en el nombre: asi se ve que se ha medido lo que toca
        with self.client.get(f"/etl/{random.choice(SOURCES)}/history?limit=1", name="history", catch_response=True) as r:
            r.request_meta["name"] = f"/etl/{{fuente}}/history?limit=1 ({r.headers.get('X-Served-By')})"
