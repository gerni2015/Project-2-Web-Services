from conftest import PASSWORD, bearer, login


def test_users_only_reach_their_own_account(api, user, admin):
    mine, other = f"/users/{user['user_id']}", f"/users/{admin['user_id']}"
    assert api.get(mine, headers=bearer(user)).status_code == 200
    for call in (api.get, api.delete):
        assert call(other, headers=bearer(user)).status_code == 403
    assert api.put(other, json={"name": "X"}, headers=bearer(user)).status_code == 403
    assert api.get("/users", headers=bearer(user)).status_code == 403
    assert api.put(f"{mine}/role", json={"role": "admin"}, headers=bearer(user)).status_code == 403
    # Y no puede colar el rol en su perfil.
    assert api.put(mine, json={"role": "admin"}, headers=bearer(user)).status_code == 400


def test_profile_update_is_partial(api, user):
    url = f"/users/{user['user_id']}"
    r = api.put(url, json={"favorites": ["cerler", "cerler"]}, headers=bearer(user))
    assert r.json()["favorites"] == ["cerler"] and r.json()["name"] == "Ana"
    assert api.put(url, json={"favorites": ["no-existe"]}, headers=bearer(user)).status_code == 400


def test_changing_password_needs_the_current_one(api, user):
    url, new = f"/users/{user['user_id']}", "otra-clave-larga"
    assert api.put(url, json={"password": new}, headers=bearer(user)).status_code == 400
    ok = api.put(url, json={"password": new, "current_password": PASSWORD}, headers=bearer(user))
    assert ok.status_code == 200
    assert api.post("/auth/refresh", json={"refresh_token": user["refresh_token"]}).status_code == 401
    login(api, "ana@example.com", new)


def test_soft_delete_closes_the_session_and_frees_the_email(api, mongo, user):
    assert api.delete(f"/users/{user['user_id']}", headers=bearer(user)).status_code == 204
    assert api.get(f"/users/{user['user_id']}", headers=bearer(user)).status_code == 401
    assert mongo.users.find_one({"email": "ana@example.com"})["active"] is False
    body = {"email": "ana@example.com", "password": PASSWORD, "name": "Ana"}
    assert api.post("/auth/register", json=body).status_code == 201


def test_admin_manages_users(api, user, admin):
    page = api.get("/users?role=user&limit=1", headers=bearer(admin)).json()
    assert page["total"] == 1 and page["items"][0]["email"] == "ana@example.com"
    url = f"/users/{user['user_id']}/role"
    assert api.put(url, json={"role": "admin"}, headers=bearer(admin)).json()["role"] == "admin"
    assert api.get("/users", headers=bearer(user)).status_code == 200  # efecto inmediato
    assert api.get("/users/no-existe", headers=bearer(admin)).status_code == 404


def test_the_last_admin_cannot_leave(api, admin):
    url = f"/users/{admin['user_id']}"
    assert api.delete(url, headers=bearer(admin)).status_code == 409
    assert api.put(f"{url}/role", json={"role": "user"}, headers=bearer(admin)).status_code == 409
