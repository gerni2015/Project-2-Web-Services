import re
from datetime import UTC, datetime
from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Query
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from ..errors import ApiError, errors, example
from ..logs import event
from ..schemas import USER_EXAMPLE, Role, RoleIn, UserOut, UserPage, UserUpdate
from ..security import AdminUser, CurrentUser, Db, hash_password, verify_password

router = APIRouter(prefix="/users", tags=["users"])


async def _find(db, user_id: str, caller: dict) -> dict:
    """Busca un usuario comprobando permisos. El permiso va antes que la existencia:
    asi un usuario normal no puede averiguar que cuentas hay."""
    if caller["role"] != "admin" and str(caller["_id"]) != user_id:
        raise ApiError(403, "forbidden", "Solo puedes ver y cambiar tu propia cuenta.")
    user = ObjectId.is_valid(user_id) and await db.users.find_one({"_id": ObjectId(user_id), "active": True})
    if not user:
        raise ApiError(404, "user_not_found", "Ese usuario no existe.")
    return user


async def _keep_one_admin(db, user: dict) -> None:
    if user["role"] == "admin" and await db.users.count_documents({"role": "admin", "active": True}) <= 1:
        raise ApiError(409, "last_admin", "Es el único administrador: nombra a otro antes.")


@router.get("", response_model=UserPage, responses=example(
    {"items": [USER_EXAMPLE], "page": 1, "limit": 20, "total": 1}, 400, 401, 403))
async def list_users(
    db: Db, _: AdminUser,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    role: Role | None = None,
    q: Annotated[str | None, Query(max_length=80, description="Busca en el nombre y el email.")] = None,
):
    """Usuarios activos, del más nuevo al más antiguo. Solo admin."""
    query: dict = {"active": True}
    if role:
        query["role"] = role
    if q:
        text = {"$regex": re.escape(q), "$options": "i"}
        query["$or"] = [{"name": text}, {"email": text}]
    cursor = db.users.find(query).sort([("created_at", -1), ("_id", 1)]).skip((page - 1) * limit).limit(limit)
    return {"items": [UserOut.of(u) async for u in cursor], "page": page, "limit": limit,
            "total": await db.users.count_documents(query)}


@router.get("/{user_id}", response_model=UserOut, responses=example(USER_EXAMPLE, 401, 403, 404))
async def get_user(user_id: str, db: Db, caller: CurrentUser):
    """Tu perfil, o el de cualquiera si eres admin."""
    return UserOut.of(await _find(db, user_id, caller))


@router.put("/{user_id}", response_model=UserOut, responses=example(USER_EXAMPLE, 400, 401, 403, 404, 409))
async def update_user(user_id: str, body: UserUpdate, db: Db, caller: CurrentUser):
    """Cambia solo los campos enviados. Para tu propia clave o email hace falta la clave actual."""
    user = await _find(db, user_id, caller)
    changes = body.model_dump(mode="json", exclude_none=True, exclude={"password", "current_password"})
    new_email = "email" in changes and changes["email"] != user["email"]
    if user["_id"] == caller["_id"] and (body.password or new_email):
        if not await verify_password(user["password_hash"], body.current_password or ""):
            raise ApiError(400, "wrong_password", "La contraseña actual no es correcta.")
    if body.password:
        changes["password_hash"] = await hash_password(body.password)
    if not changes:
        raise ApiError(400, "nothing_to_change", "No has enviado ningún cambio.")
    try:
        user = await db.users.find_one_and_update(
            {"_id": user["_id"], "active": True}, {"$set": changes}, return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:
        raise ApiError(409, "email_taken", "Ya hay una cuenta con ese email.") from None
    if user is None:
        raise ApiError(404, "user_not_found", "Ese usuario no existe.")
    if body.password:  # cierra las sesiones abiertas
        await db.refresh_tokens.delete_many({"user_id": user["_id"]})
    event("user_updated", target_user_id=user_id, changed=sorted(changes))
    return UserOut.of(user)


@router.delete("/{user_id}", status_code=204, responses=errors(401, 403, 404, 409))
async def delete_user(user_id: str, db: Db, caller: CurrentUser):
    """Borrado lógico: la cuenta queda desactivada, no se elimina."""
    user = await _find(db, user_id, caller)
    await _keep_one_admin(db, user)
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"active": False, "deleted_at": datetime.now(UTC)}})
    await db.refresh_tokens.delete_many({"user_id": user["_id"]})
    event("user_deleted", target_user_id=user_id)


@router.put("/{user_id}/role", response_model=UserOut, responses=example(USER_EXAMPLE, 400, 401, 403, 404, 409))
async def change_role(user_id: str, body: RoleIn, db: Db, caller: AdminUser):
    """Cambia el rol. Solo admin. Tiene efecto en la siguiente petición de esa persona."""
    user = await _find(db, user_id, caller)
    if body.role != "admin":
        await _keep_one_admin(db, user)
    user = await db.users.find_one_and_update(
        {"_id": user["_id"]}, {"$set": {"role": body.role}}, return_document=ReturnDocument.AFTER)
    event("role_changed", target_user_id=user_id, role=body.role)
    return UserOut.of(user)
