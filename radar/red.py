"""Descargas con reintentos. Un error de red nunca sale como excepción genérica."""
import time
from pathlib import Path

import httpx

ESPERAS = (5, 20)  # segundos entre los 3 intentos
LIMITE = httpx.Timeout(60, read=300)


class ErrorDescarga(Exception):
    def __init__(self, mensaje: str, codigo: int | None = None):
        super().__init__(mensaje)
        self.codigo = codigo


def _intentar(accion):
    for espera in (*ESPERAS, None):
        try:
            return accion()
        except httpx.HTTPError as e:
            error = ErrorDescarga(f"no respondió ({type(e).__name__})")
        except ErrorDescarga as e:
            error = e
            if e.codigo and e.codigo < 500 and e.codigo != 429:
                raise  # repetir no lo arregla
        if espera is None:
            raise error
        time.sleep(espera)


def descargar(cliente: httpx.Client, url: str, destino: Path) -> None:
    def accion():
        with cliente.stream("GET", url, timeout=LIMITE) as r:
            if r.status_code != 200:
                raise ErrorDescarga(f"respondió con código {r.status_code}", r.status_code)
            with destino.open("wb") as f:
                for bloque in r.iter_bytes(1 << 20):
                    f.write(bloque)

    _intentar(accion)


def obtener(cliente: httpx.Client, url: str) -> httpx.Response:
    def accion():
        r = cliente.get(url, timeout=LIMITE)
        if r.status_code != 200:
            raise ErrorDescarga(f"respondió con código {r.status_code}", r.status_code)
        return r

    return _intentar(accion)
