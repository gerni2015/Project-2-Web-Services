"""Llamadas a APIs externas: tiempo limite, un reintento con espera y certificado comprobado."""
import asyncio
import ssl
from functools import lru_cache
from pathlib import Path

import httpx

CERTS = Path("/certs")  # certificado del antivirus, si lo hay: ver README
TRIES, PAUSE = 2, 0.5
# Nombre de la app, que piden algunas fuentes (LiftRadar) para avisar si algo cambia. Sin datos personales.
USER_AGENT = "pyrenees-snow/1.0 (proyecto universitario, UdL)"


@lru_cache
def _tls() -> ssl.SSLContext:
    """Comprueba siempre el certificado. Si hay un antivirus que firma el HTTPS, anade el suyo."""
    context = ssl.create_default_context()
    for cert in CERTS.glob("*.crt"):
        context.load_verify_locations(cert)
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT  # esos certificados no siguen la norma al detalle
    return context


async def _get(url: str, params: dict | None, timeout: float) -> httpx.Response:
    """Reintenta los fallos pasajeros (red, 5xx o 429, demasiadas peticiones), esperando el doble cada vez.

    Los demas errores del cliente (otros 4xx) no se reintentan: repetir la misma peticion daria lo mismo.
    """
    async with httpx.AsyncClient(timeout=timeout, verify=_tls(), headers={"User-Agent": USER_AGENT}) as http:
        for attempt in range(TRIES):
            try:
                response = await http.get(url, params=params)
                response.raise_for_status()
                return response
            except httpx.HTTPError as exc:
                code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                passing = code is None or code >= 500 or code == 429
                if attempt == TRIES - 1 or not passing:
                    raise
                await asyncio.sleep(PAUSE * 2**attempt)
    raise AssertionError("no se llega aqui")


async def get_json(url: str, params: dict, timeout: float):
    return (await _get(url, params, timeout)).json()


async def get_bytes(url: str, timeout: float) -> bytes:
    """Para las fuentes que dan XML (trafico): el texto tal cual, sin convertir."""
    return (await _get(url, None, timeout)).content
