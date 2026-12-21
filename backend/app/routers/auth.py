from datetime import UTC, datetime

from bson import ObjectId
from fastapi import APIRouter, Request
from pymongo.errors import DuplicateKeyError

from ..cache import check_rate
from ..config import get_settings
from ..errors import ApiError, errors, example
from ..logs import event
from ..schemas import TOKENS_EXAMPLE, USER_EXAMPLE, LoginIn, RefreshIn, RegisterIn, TokensOut, UserOut
from ..security import Db, OptionalUser, decode, hash_password, issue_tokens, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201, response_model=UserOut,
             responses=example(USER_EXAMPLE, 400, 403, 409, status=201))
async def register(body: RegisterIn, db: Db, caller: OptionalUser):
    """Crea una cuenta. El rol es `user`; solo un admin puede crear otro admin."""
    if body.role == "admin" and (caller is None or caller["role"] != "admin"):
        raise ApiError(403, "forbidden", "Solo un administrador puede crear administradores.")
    doc = {"email": body.email, "name": body.name, "role": body.role, "active": True, "favorites": [],
           "password_hash": await hash_password(body.password), "created_at": datetime.now(UTC)}
    try:
        await db.users.insert_one(doc)
    except DuplicateKeyError:
        raise ApiError(409, "email_taken", "Ya hay una cuenta con ese email.") from None
    event("user_registered", new_user_id=str(doc["_id"]), role=body.role)
    return UserOut.of(doc)


@router.post("/login", response_model=TokensOut, responses=example(TOKENS_EXAMPLE, 400, 401, 429))
async def login(body: LoginIn, db: Db, request: Request):
    """Devuelve los tokens. El error es el mismo si falla el email o la clave."""
    await check_rate(request.app.state.redis, f"login:{body.email}", get_settings().login_limit_per_minute)
    user = await db.users.find_one({"email": body.email, "active": True})
    if not await verify_password(user and user["password_hash"], body.password):
        event("login_failed", 30)
        raise ApiError(401, "bad_credentials", "El email o la contraseña no son correctos.")
    event("login", logged_user_id=str(user["_id"]), user=user["email"], role=user["role"])
    return await issue_tokens(db, user)


@router.post("/refresh", response_model=TokensOut, responses=example(TOKENS_EXAMPLE, 400, 401))
async def refresh(body: RefreshIn, db: Db):
    """Cambia un refresh token por tokens nuevos. Cada refresh token vale una sola vez."""
    claims = decode(body.refresh_token, "refresh")
    used = await db.refresh_tokens.find_one_and_delete({"_id": claims["jti"]})
    user = used and await db.users.find_one({"_id": ObjectId(claims["sub"]), "active": True})
    if not user:
        raise ApiError(401, "invalid_token", "La sesión no es válida o ha caducado.")
    return await issue_tokens(db, user)


@router.post("/logout", status_code=204, responses=errors(400, 401))
async def logout(body: RefreshIn, db: Db):
    """Anula el refresh token."""
    claims = decode(body.refresh_token, "refresh")
    if (await db.refresh_tokens.delete_one({"_id": claims["jti"]})).deleted_count == 0:
        raise ApiError(401, "invalid_token", "La sesión no es válida o ha caducado.")
