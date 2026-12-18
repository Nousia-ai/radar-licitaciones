import unicodedata
from datetime import datetime

from radar.config import TZ


def sin_acentos(texto: str) -> str:
    """Mayúsculas, sin acentos y con espacios simples, para comparar textos."""
    plano = unicodedata.normalize("NFD", texto or "")
    return " ".join("".join(c for c in plano if not unicodedata.combining(c)).upper().split())


def fecha_hora(texto: str) -> datetime | None:
    try:
        return datetime.strptime((texto or "").strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
    except ValueError:
        return None
