"""Redis: cache de /analytics y limite de peticiones.

Si Redis no responde, la API sigue funcionando sin cache y sin limite.
"""
import json
import time

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import get_settings
from .errors import ApiError
from .logs import event

PREFIX = "analytics:"


def create_redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url, decode_responses=True, socket_timeout=0.5, socket_connect_timeout=0.5
    )


async def cached(request: Request, compute) -> Response:
    """Devuelve la respuesta guardada o la calcula con `compute()` y la guarda."""
    settings, redis = get_settings(), request.app.state.redis
    query = "&".join(f"{k}={v}" for k, v in sorted(request.query_params.multi_items()))
    key = f"{PREFIX}{request.url.path}?{query}"

    if settings.cache_enabled:
        try:
            if hit := await redis.get(key):
                return Response(hit, media_type="application/json", headers={"X-Cache": "HIT"})
        except RedisError as exc:
            event("cache_unavailable", 30, error=type(exc).__name__)

    body = json.dumps(jsonable_encoder(await compute()), ensure_ascii=False)

    if settings.cache_enabled:
        try:
            await redis.set(key, body, ex=settings.cache_ttl_seconds)
        except RedisError:
            pass
    return Response(body, media_type="application/json", headers={"X-Cache": "MISS"})


async def clear_cache(redis: Redis) -> None:
    """Llamar despues de cargar datos nuevos para que se vean al momento."""
    async for key in redis.scan_iter(f"{PREFIX}*"):
        await redis.delete(key)


async def check_rate(redis: Redis, who: str, limit: int) -> None:
    """Ventana fija de un minuto."""
    now = int(time.time())
    key = f"rate:{who}:{now // 60}"
    try:
        async with redis.pipeline(transaction=True) as pipe:
            count, _ = await pipe.incr(key).expire(key, 70).execute()
    except RedisError as exc:
        event("rate_limit_unavailable", 30, error=type(exc).__name__)
        return
    if count > limit:
        wait = 60 - now % 60
        raise ApiError(429, "too_many_requests", f"Demasiadas peticiones. Espera {wait} segundos.",
                       headers={"Retry-After": str(wait)})
