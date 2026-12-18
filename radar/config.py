import os
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Mexico_City")


def variable(nombre: str) -> str:
    valor = os.environ.get(nombre, "")
    if not valor:
        raise RuntimeError(f"Falta la variable de entorno {nombre}")
    return valor
