"""Contraseñas, tokens y permisos."""
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from bson import ObjectId
from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.asynchronous.database import AsyncDatabase

from .cache import check_rate
from .config import get_settings
from .errors import ApiError

ALGORITHM = "HS256"
_hasher = PasswordHasher()
# Se comprueba contra este hash cuando el email no existe, para tardar lo mismo
# que con una cuenta real y no revelar que cuentas hay.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


async def hash_password(password: str) -> str:
    return await run_in_threadpool(_hasher.hash, password)


async def verify_password(hashed: str | None, password: str) -> bool:
    def check() -> bool:
        try:
            return _hasher.verify(hashed or _DUMMY_HASH, password)
        except (Argon2Error, InvalidHashError):
            return False

    return await run_in_threadpool(check) and hashed is not None


def _encode(kind: str, user_id: str, lifetime: timedelta) -> tuple[str, str, datetime]:
    now = datetime.now(UTC)
    jti, expires = secrets.token_urlsafe(16), now + lifetime
    claims = {"sub": user_id, "type": kind, "jti": jti, "iat": now, "exp": expires}
    return jwt.encode(claims, get_settings().jwt_secret, ALGORITHM), jti, expires


def decode(token: str, kind: str) -> dict:
    try:
        claims = jwt.decode(
            token, get_settings().jwt_secret, algorithms=[ALGORITHM],
            options={"require": ["exp", "sub", "jti", "type"]},
        )
    except jwt.PyJWTError:
        claims = None
    if not claims or claims["type"] != kind or not ObjectId.is_valid(claims["sub"]):
        raise ApiError(401, "invalid_token", "La sesión no es válida o ha caducado.")
    return claims


async def issue_tokens(db: AsyncDatabase, user: dict) -> dict:
    settings, user_id = get_settings(), str(user["_id"])
    access_life = timedelta(minutes=settings.access_token_minutes)
    access, _, _ = _encode("access", user_id, access_life)
    refresh, jti, expires = _encode("refresh", user_id, timedelta(days=settings.refresh_token_days))
    # Solo se guarda el identificador: con la base de datos no se puede rehacer el token.
    await db.refresh_tokens.insert_one({"_id": jti, "user_id": user["_id"], "expires_at": expires})
    return {"access_token": access, "refresh_token": refresh, "token_type": "bearer",
            "expires_in": int(access_life.total_seconds()), "role": user["role"], "user_id": user_id}


def get_db(request: Request) -> AsyncDatabase:
    return request.app.state.db


Db = Annotated[AsyncDatabase, Depends(get_db)]
_bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]


async def optional_user(request: Request, db: Db, credentials: Credentials) -> dict | None:
    if credentials is None:
        return None
    claims = decode(credentials.credentials, "access")
    # El usuario se lee siempre de la base de datos: si lo borran o le cambian
    # el rol, el efecto es inmediato aunque su token siga vigente.
    user = await db.users.find_one({"_id": ObjectId(claims["sub"]), "active": True})
    if user is None:
        raise ApiError(401, "invalid_token", "La sesión no es válida o ha caducado.")
    request.state.user_id = str(user["_id"])
    request.state.user, request.state.role = user["email"], user["role"]  # para los logs
    await check_rate(request.app.state.redis, f"user:{user['_id']}", get_settings().rate_limit_per_minute)
    return user


async def visitor(request: Request, user: Annotated[dict | None, Depends(optional_user)]) -> None:
    """Para lo que se puede ver sin cuenta. Sin sesion, el limite va por direccion IP.

    X-Real-IP la pone nginx. El puerto de la API solo se publica en este ordenador,
    asi que desde fuera no se puede falsificar.
    """
    if user is None:
        ip = request.headers.get("x-real-ip") or (request.client.host if request.client else "?")
        await check_rate(request.app.state.redis, f"ip:{ip[:45]}", get_settings().rate_limit_per_minute)


async def current_user(user: Annotated[dict | None, Depends(optional_user)]) -> dict:
    if user is None:
        raise ApiError(401, "not_authenticated", "Tienes que iniciar sesión.", {"WWW-Authenticate": "Bearer"})
    return user


async def admin_user(user: Annotated[dict, Depends(current_user)]) -> dict:
    if user["role"] != "admin":
        raise ApiError(403, "forbidden", "Solo un administrador puede hacer esto.")
    return user


OptionalUser = Annotated[dict | None, Depends(optional_user)]
CurrentUser = Annotated[dict, Depends(current_user)]
AdminUser = Annotated[dict, Depends(admin_user)]
