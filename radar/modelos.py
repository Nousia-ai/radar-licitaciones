from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass(frozen=True)
class Concurso:
    fuente: str  # "comprasmx" | "senado"
    clave: str  # única dentro de la fuente
    numero: str
    titulo: str
    descripcion: str = ""
    institucion: str = ""
    orden_gobierno: str = ""
    estado: str = ""
    tipo_elemento: str = ""
    tipo_procedimiento: str = ""
    partidas: tuple[str, ...] = ()
    participacion: str = ""
    estatus: str = ""
    publicado: datetime | None = None
    aclaraciones: datetime | None = None
    apertura: datetime | None = None
    fallo: datetime | None = None
    limite_bases: date | None = None
    url: str = ""


@dataclass
class ResultadoFuente:
    fuente: str
    ok: bool
    concursos: list[Concurso] = field(default_factory=list)
    leidos: dict[int, int] = field(default_factory=dict)  # registros por año
    error: str | None = None
    avisos: list[str] = field(default_factory=list)  # cosas que una persona debe ver; no son fallas
