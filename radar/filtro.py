import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from psycopg import Connection
from psycopg.rows import dict_row

from radar.almacen import COLS
from radar.config import TZ
from radar.modelos import Concurso
from radar.normaliza import sin_acentos

ABIERTOS = {"VIGENTE", "EN ACLARACIONES", "EN REPREGUNTAS"}
DIAS_SIN_APERTURA = 45  # sin fecha de apertura, un concurso se da por cerrado tras este plazo
ALIAS = {"CDMX": "CIUDAD DE MEXICO", "ESTADO DE MEXICO": "MEXICO", "EDOMEX": "MEXICO"}
ESTADOS = {sin_acentos(e) for e in (
    "Aguascalientes, Baja California, Baja California Sur, Campeche, Chiapas, Chihuahua, Ciudad de México, Coahuila, "
    "Colima, Durango, Guanajuato, Guerrero, Hidalgo, Jalisco, México, Michoacán, Morelos, Nayarit, Nuevo León, Oaxaca, "
    "Puebla, Querétaro, Quintana Roo, San Luis Potosí, Sinaloa, Sonora, Tabasco, Tamaulipas, Tlaxcala, Veracruz, "
    "Yucatán, Zacatecas").split(",")}


TIPOS = {sin_acentos(t) for t in (
    "Licitación pública", "Licitación pública (concurso)", "Invitación a cuando menos tres personas", "Adjudicación directa",
    "Adjudicación directa sin solicitud de cotización", "Contrato específico derivado de acuerdo marco",
    "Asignación directa de contrato específico derivado de acuerdo marco", "Contrataciones entre entes públicos")}
MAX_DIAS = 30


class Resultado(StrEnum):
    COINCIDE = "COINCIDE"
    REVISAR = "REVISAR"
    DESCARTADO = "DESCARTADO"


@dataclass(frozen=True)
class Criterios:
    estados: frozenset[str]
    tipos: frozenset[str]
    partidas: tuple[str, ...]
    partidas_excluidas: tuple[str, ...]
    palabras: tuple[str, ...]
    exclusiones: tuple[str, ...]
    dias_minimos: int


def _lista(valor: str) -> tuple[str, ...]:
    return tuple(" ".join(x.split()) for x in re.split(r"[,\n;]", valor or "") if x.strip())


def _con_datos(valor):
    if not (lista := _lista(valor)):
        raise ValueError("está vacío")
    return lista


def _estados(valor):
    salida = set()
    for e in _con_datos(valor):
        n = ALIAS.get(sin_acentos(e), sin_acentos(e))
        if n not in ESTADOS:
            raise ValueError(f"no reconozco el estado «{e}»")
        salida.add(n)
    return frozenset(salida)


def _tipos(valor):
    for t in (lista := _con_datos(valor)):
        if sin_acentos(t) not in TIPOS:
            raise ValueError(f"no reconozco el tipo de procedimiento «{t}»")
    return frozenset(sin_acentos(t) for t in lista)


def _numeros(valor):
    for p in (lista := _lista(valor)):
        if not p.isdigit():
            raise ValueError(f"«{p}» no es un número de partida")
    return lista


def _partidas(valor):
    _con_datos(valor)
    return _numeros(valor)


def _dias(valor):
    if not (valor or "").strip().isdigit():
        raise ValueError("debe ser un número entero")
    if int(valor) > MAX_DIAS:
        raise ValueError(f"no puede pasar de {MAX_DIAS}")
    return int(valor)


LECTORES = {
    "estados": _estados,
    "tipos": _tipos,
    "partidas": _partidas,
    "partidas_excluidas": _numeros,
    "palabras": lambda v: tuple(x.lower() for x in _con_datos(v)),
    "exclusiones": lambda v: tuple(x.lower() for x in _lista(v)),
    "dias_minimos": _dias,
}
INICIALES = {
    "estados": "Ciudad de México, México, Puebla, Tlaxcala, Hidalgo, Morelos, Querétaro",
    "tipos": "Licitación pública",
    "partidas": "216, 271, 274, 275",
    "partidas_excluidas": "35",
    "palabras": "limpieza, jarcería, jarciería, detergente, papel higiénico, uniformes, vestuario, blancos",
    "exclusiones": "servicio de limpieza, servicio integral de limpieza, mantenimiento, desazolve",
    "dias_minimos": "3",
}


def cargar_criterios(con: Connection) -> tuple[Criterios, list[str]]:
    filas = {n: (v, u) for n, v, u in con.execute("select nombre, valor, ultimo_valido from criterios")}
    valores, avisos = {}, []
    for nombre, leer in LECTORES.items():
        if nombre not in filas:
            valores[nombre] = leer(INICIALES[nombre])
            avisos.append(f"Falta el criterio «{nombre}»; se usa el valor inicial.")
            continue
        valor, ultimo = filas[nombre]
        try:
            valores[nombre] = leer(valor)
            if valor != ultimo:
                con.execute("update criterios set ultimo_valido = valor where nombre = %s", (nombre,))
        except ValueError as e:
            try:
                valores[nombre] = leer(ultimo)
            except ValueError:
                ultimo = INICIALES[nombre]
                valores[nombre] = leer(ultimo)
            avisos.append(f"El criterio «{nombre}» {e}; se usa el último valor válido: {ultimo}")
    return Criterios(**valores), avisos


def esta_abierto(c: Concurso, ahora: datetime) -> bool:
    if sin_acentos(c.estatus) not in ABIERTOS:
        return False
    if c.limite_bases and c.limite_bases < ahora.astimezone(TZ).date():
        return False  # sin bases compradas ya no se puede participar
    if c.apertura:
        return c.apertura > ahora
    return c.publicado is None or c.publicado + timedelta(days=DIAS_SIN_APERTURA) > ahora


def _contiene(texto: str, frase: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(sin_acentos(frase))}(?!\w)", texto) is not None


def evaluar(c: Concurso, cr: Criterios) -> tuple[Resultado, str]:
    senado = c.fuente == "senado"
    if not senado:
        if not sin_acentos(c.tipo_elemento).startswith("PROCEDIMIENTO"):
            return Resultado.DESCARTADO, "es un proyecto de convocatoria"
        if sin_acentos(c.tipo_procedimiento) not in cr.tipos:
            return Resultado.DESCARTADO, "otro tipo de procedimiento"
        if sin_acentos(c.estado) not in cr.estados:
            return Resultado.DESCARTADO, "otro estado"
    for p in c.partidas:
        if p.startswith(cr.partidas):
            return Resultado.COINCIDE, f"partida {p}"
    titulo = sin_acentos(c.titulo)
    texto = f"{titulo} {sin_acentos(c.descripcion)}"
    palabra = next((p for p in cr.palabras if _contiene(texto, p)), None)
    if palabra is None and senado and not c.descripcion and c.apertura is None:
        if not any(_contiene(titulo, e) for e in cr.exclusiones):
            return Resultado.REVISAR, "el Senado no detalla qué compra"
    if palabra is None:
        return Resultado.DESCARTADO, "sin relación con los criterios"
    if cr.partidas_excluidas and any(p.startswith(cr.partidas_excluidas) for p in c.partidas):
        return Resultado.DESCARTADO, "partida excluida"
    if excluida := next((e for e in cr.exclusiones if _contiene(titulo, e)), None):
        return Resultado.DESCARTADO, f"excluido por «{excluida}»"
    return (Resultado.COINCIDE if senado else Resultado.REVISAR), f"menciona {palabra}"


def a_concurso(fila: dict) -> Concurso:
    return Concurso(**{k: tuple(fila[k]) if k == "partidas" else fila[k] for k in COLS})


def reevaluar_todo(con: Connection, cr: Criterios, ahora: datetime) -> None:
    """Aplica los criterios a todo lo guardado. Conserva los resúmenes de IA existentes."""
    with con.transaction(), con.cursor() as cur:
        cur.execute("create temp table nuevas (concurso_id bigint, resultado text, motivo text) on commit drop")
        with con.cursor(row_factory=dict_row) as lee:
            lee.execute(f"select id, {', '.join(COLS)} from concursos")
            filas = [(f["id"], *evaluar(a_concurso(f), cr)) for f in lee]
        with cur.copy("copy nuevas from stdin") as copia:
            for i, r, m in filas:
                copia.write_row((i, str(r), m))
        cur.execute(
            "insert into evaluaciones (concurso_id, resultado, motivo, evaluado) select *, %s from nuevas "
            "on conflict (concurso_id) do update set resultado = excluded.resultado, motivo = excluded.motivo, "
            "evaluado = excluded.evaluado "
            "where (evaluaciones.resultado, evaluaciones.motivo) is distinct from (excluded.resultado, excluded.motivo)",
            (ahora,),
        )
        cur.execute("drop table nuevas")
