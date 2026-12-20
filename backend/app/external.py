"""Llamadas a APIs externas: tiempo limite, un reintento y certificado comprobado."""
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
    """Reintenta los fallos pasajeros (red o 5xx); los demas los deja salir."""
    async with httpx.AsyncClient(timeout=timeout, verify=_tls(), headers={"User-Agent": USER_AGENT}) as http:
        for attempt in range(TRIES):
            try:
                response = await http.get(url, params=params)
                response.raise_for_status()
                return response
            except httpx.HTTPError as exc:
                passing = not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code >= 500
                if attempt == TRIES - 1 or not passing:
                    raise
                await asyncio.sleep(PAUSE * 2**attempt)
    raise AssertionError("no se llega aqui")


async def get_json(url: str, params: dict, timeout: float):
    return (await _get(url, params, timeout)).json()


async def get_bytes(url: str, timeout: float) -> bytes:
    """Para las fuentes que dan XML (trafico): el texto tal cual, sin convertir."""
    return (await _get(url, None, timeout)).content
