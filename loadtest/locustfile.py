"""Prueba de carga contra nuestra propia API (nunca contra las APIs publicas).

Cada usuario simulado crea su cuenta, entra y consulta tres endpoints analiticos.
Al terminar, borra la cuenta. Instrucciones en el README.
"""
import random
from uuid import uuid4

from locust import HttpUser, between, task

RESORTS = ["cerler", "baqueira-beret", "grandvalira", "la-molina", "formigal-panticosa"]


class Skier(HttpUser):
    wait_time = between(0.3, 0.7)

    def on_start(self):
        account = {"email": f"carga-{uuid4().hex}@example.com", "password": uuid4().hex}
        self.client.post("/auth/register", json={**account, "name": "Carga"}, name="(preparar cuenta)")
        tokens = self.client.post("/auth/login", json=account, name="(preparar cuenta)").json()
        self.user_id = tokens["user_id"]
        self.client.headers["Authorization"] = f"Bearer {tokens['access_token']}"

    def on_stop(self):
        self.client.delete(f"/users/{self.user_id}", name="(preparar cuenta)")

    @task(3)
    def overview(self):
        self.client.get("/analytics/overview")

    @task(2)
    def compare(self):
        self.client.get("/analytics/regions/compare")

    @task(1)
    def history(self):
        resort = random.choice(RESORTS)
        self.client.get(f"/analytics/snow-vs-open-slopes?resort_id={resort}", name="/analytics/snow-vs-open-slopes")
