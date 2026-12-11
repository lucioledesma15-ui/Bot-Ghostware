"""
license_api.py — Cliente HTTP del servidor de licencias (Flask en Railway).

Contrato que asume el bot:

    POST {licencias.api_url}/api/licenses
    Headers: X-API-Key: {licencias.api_key}
    Body:    {"key": "GW-...", "product": "GhostWare Pro",
              "discord_user_id": 123456789,
              "expires_at": "2026-01-10T12:00:00+00:00"}
    Éxito:   200 o 201

Si tu Flask usa otra ruta, otros nombres de campo u otra cabecera, se cambia
solamente en registrar().
"""
import asyncio
import logging

import aiohttp

import database as db

log = logging.getLogger(__name__)


class LicenseAPIError(RuntimeError):
    """El servidor de licencias rechazó la operación o no respondió."""


def _cfg() -> dict:
    return db.load_config().get("licencias") or {}


def configurado() -> bool:
    return bool((_cfg().get("api_url") or "").strip())


async def registrar(*, key: str, producto: str, user_id: int, expira: str) -> None:
    """Registra (o actualiza) una key en el servidor de licencias."""
    cfg = _cfg()
    base = (cfg.get("api_url") or "").strip().rstrip("/")
    if not base:
        raise LicenseAPIError("Falta configurar 'licencias.api_url' en config.json.")

    payload = {
        "key": key,
        "product": producto,
        "discord_user_id": user_id,
        "expires_at": expira,
    }
    headers = {"X-API-Key": cfg.get("api_key") or ""}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(f"{base}/api/licenses", json=payload, headers=headers) as response:
                if response.status not in (200, 201):
                    body = (await response.text())[:300]
                    raise LicenseAPIError(f"HTTP {response.status}: {body}")
    except aiohttp.ClientError as exc:
        raise LicenseAPIError(f"No se pudo conectar a {base}: {exc}") from exc
    except asyncio.TimeoutError as exc:
        raise LicenseAPIError("El servidor de licencias no respondió a tiempo.") from exc


async def reset_hwid(*, key: str | None = None, user_id: int | None = None) -> int:
    """Libera el HWID de una key (o de todas las de un usuario). Devuelve cuántas se resetearon."""
    cfg = _cfg()
    base = (cfg.get("api_url") or "").strip().rstrip("/")
    if not base:
        raise LicenseAPIError("Falta configurar 'licencias.api_url' en config.json.")

    payload = {}
    if key:
        payload["key"] = key
    if user_id is not None:
        payload["discord_user_id"] = user_id

    headers = {"X-API-Key": cfg.get("api_key") or ""}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(f"{base}/api/admin/hwid-reset", json=payload, headers=headers) as response:
                body = await response.json(content_type=None)
                if response.status != 200:
                    raise LicenseAPIError(f"HTTP {response.status}: {body}")
                return int(body.get("reseteos", 0))
    except aiohttp.ClientError as exc:
        raise LicenseAPIError(f"No se pudo conectar a {base}: {exc}") from exc
    except asyncio.TimeoutError as exc:
        raise LicenseAPIError("El servidor de licencias no respondió a tiempo.") from exc
