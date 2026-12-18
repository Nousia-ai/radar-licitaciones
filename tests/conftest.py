import os
from pathlib import Path

import httpx
import psycopg
import pytest

from radar.db import crear_esquema

DATOS = Path(__file__).parent / "datos"


def respuesta(texto="", codigo=200):
    cuerpo = texto if isinstance(texto, bytes) else texto.encode("utf-8")
    return httpx.Response(codigo, content=cuerpo)


def cliente(rutas):
    """rutas: {fragmento de URL: Response | Exception}. Lo no listado da 404."""

    def atender(pet):
        for parte, r in rutas.items():
            if parte in str(pet.url):
                if isinstance(r, Exception):
                    raise r
                return httpx.Response(r.status_code, content=r.content)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(atender))


@pytest.fixture(autouse=True)
def sin_esperas(monkeypatch):
    monkeypatch.setattr("radar.red.ESPERAS", (0, 0))
    monkeypatch.setattr("radar.fuentes.comprasmx.MINIMO_INICIAL", {2026: 5}, raising=False)  # la muestra es pequeña


@pytest.fixture
def con():
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as c:
        c.execute("drop schema public cascade; create schema public")
        crear_esquema(c)
        yield c
