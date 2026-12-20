import jwt
from conftest import PASSWORD, bearer, login

from app.config import get_settings


def test_register_never_returns_or_stores_the_password(api, mongo):
    r = api.post("/auth/register", json={"email": "Ana@Example.com", "password": PASSWORD, "name": "Ana"})
    assert r.status_code == 201
    assert r.json()["email"] == "ana@example.com" and r.json()["role"] == "user"
    assert "password" not in r.text
    stored = mongo.users.find_one({"email": "ana@example.com"})
    assert stored["password_hash"].startswith("$argon2") and PASSWORD not in str(stored)


def test_register_rejects_duplicates_and_bad_input(api, user):
    again = api.post("/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Otra"})
    assert again.status_code == 409
    bad = api.post("/auth/register", json={"email": "no-es-email", "password": "corta", "name": "X"})
    assert bad.status_code == 400
    assert {d["field"] for d in bad.json()["error"]["details"]} == {"email", "password"}


def test_only_an_admin_can_create_an_admin(api, user, admin):
    body = {"email": "jefa@example.com", "password": PASSWORD, "name": "Jefa", "role": "admin"}
    assert api.post("/auth/register", json=body).status_code == 403
    assert api.post("/auth/register", json=body, headers=bearer(user)).status_code == 403
    created = api.post("/auth/register", json=body, headers=bearer(admin))
    assert created.status_code == 201 and created.json()["role"] == "admin"


def test_wrong_email_and_wrong_password_look_the_same(api, user):
    a = api.post("/auth/login", json={"email": "ana@example.com", "password": "incorrecta"})
    b = api.post("/auth/login", json={"email": "nadie@example.com", "password": "incorrecta"})
    assert a.status_code == b.status_code == 401
    a, b = a.json()["error"], b.json()["error"]
    a.pop("request_id"), b.pop("request_id")
    assert a == b


def test_refresh_token_works_once_and_logout_cancels_it(api, user):
    first = api.post("/auth/refresh", json={"refresh_token": user["refresh_token"]})
    assert first.status_code == 200
    assert api.post("/auth/refresh", json={"refresh_token": user["refresh_token"]}).status_code == 401
    token = {"refresh_token": first.json()["refresh_token"]}
    assert api.post("/auth/logout", json=token).status_code == 204
    assert api.post("/auth/refresh", json=token).status_code == 401


def test_bad_tokens_are_rejected(api, user):
    get = lambda token: api.get("/analytics/overview", headers={"Authorization": f"Bearer {token}"}).status_code
    claims = jwt.decode(user["access_token"], options={"verify_signature": False})
    assert api.get(f"/users/{user['user_id']}").status_code == 401  # sin token
    assert get("basura") == 401
    assert get(user["refresh_token"]) == 401  # un refresh token no sirve para entrar
    assert get(jwt.encode(claims, "otra-clave-que-no-es-la-del-servidor!", "HS256")) == 401
    assert get(jwt.encode({**claims, "exp": 1}, get_settings().jwt_secret, "HS256")) == 401


def test_login_is_limited(api, user):
    codes = [api.post("/auth/login", json={"email": "ana@example.com", "password": "mal"}).status_code for _ in range(22)]
    # 22 intentos: aunque el minuto cambie a mitad, en uno de los dos se pasa de 10.
    assert codes[0] == 401 and 429 in codes
