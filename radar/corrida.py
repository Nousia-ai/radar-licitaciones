import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from radar.almacen import COLS, guardar, leidos_previos
from radar.config import TZ
from radar.filtro import a_concurso, cargar_criterios, esta_abierto, reevaluar_todo
from radar.fuentes import comprasmx, dof, senado
from radar.modelos import ResultadoFuente

BLOQUEO = 7216
DIAS_ATRAS = 30
log = logging.getLogger("radar")


class CorridaEnCurso(Exception):
    pass


@contextmanager
def bloqueo(con: Connection):
    """Una corrida y una alerta nunca trabajan a la vez: así ningún cambio queda entre las dos."""
    if not con.execute("select pg_try_advisory_lock(%s)", (BLOQUEO,)).fetchone()[0]:
        raise CorridaEnCurso
    try:
        yield
    finally:
        con.execute("select pg_advisory_unlock(%s)", (BLOQUEO,))


@dataclass
class ResumenCorrida:
    fuentes: list[dict]
    por_resumir: list[dict]
    avisos: list[str]


def _desde_dof(con: Connection, ahora: datetime):
    hoy = ahora.astimezone(TZ).date()
    ultima = con.execute("select max(inicio) from corridas where fuente = 'dof' and ok").fetchone()[0]
    tope = hoy - timedelta(days=DIAS_ATRAS)
    return max(ultima.astimezone(TZ).date(), tope) if ultima else tope


def abiertos(con: Connection, ahora: datetime) -> list[dict]:
    """Concursos relevantes en los que aún se puede participar, por cierre más próximo."""
    with con.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"select c.id, {', '.join('c.' + x for x in COLS)}, e.resultado, e.motivo, e.ia from concursos c "
            "join evaluaciones e on e.concurso_id = c.id where e.resultado in ('COINCIDE', 'REVISAR') "
            "order by c.apertura nulls last, c.id"
        )
        return [f for f in cur if esta_abierto(a_concurso(f), ahora)]


def _para_ia(f: dict) -> dict:
    def fecha(v):
        return v.isoformat() if v else None

    return {
        "id": f["id"], "numero": f["numero"], "titulo": f["titulo"], "descripcion": f["descripcion"],
        "institucion": f["institucion"], "estado": f["estado"], "partidas": f["partidas"],
        "limite_bases": fecha(f["limite_bases"]), "aclaraciones": fecha(f["aclaraciones"]), "apertura": fecha(f["apertura"]),
    }


def ejecutar(con: Connection, ahora: datetime, cliente: httpx.Client) -> ResumenCorrida:
    with bloqueo(con):
        hoy = ahora.astimezone(TZ).date()
        lecturas = [
            ("comprasmx", lambda: comprasmx.extraer(hoy, leidos_previos(con, "comprasmx"), cliente)),
            ("senado", lambda: senado.extraer(cliente, hoy)),
            ("dof", lambda: dof.extraer(_desde_dof(con, ahora), hoy, cliente)),
        ]
        fuentes = []
        for nombre, leer in lecturas:
            nuevos = cambiados = 0
            try:
                r = leer()
                concursos = r.concursos
                if nombre == "senado":  # el Diario Oficial trae más detalle: su versión manda
                    conocidos = {x for (x,) in con.execute("select clave from concursos where fuente = 'senado'")}
                    concursos = [c for c in concursos if c.clave not in conocidos]
                if concursos:
                    g = guardar(con, concursos, ahora)
                    nuevos, cambiados = g.nuevos, g.cambiados
            except Exception as e:
                log.exception("Falla inesperada en %s", nombre)
                r = ResultadoFuente(nombre, False, error=f"error interno al leer la fuente ({type(e).__name__})")
            con.execute(
                "insert into corridas (inicio, fin, fuente, ok, leidos, error, avisos) values (%s, now(), %s, %s, %s, %s, %s)",
                (ahora, nombre, r.ok, Jsonb(r.leidos), r.error, r.avisos),
            )
            fuentes.append({"fuente": nombre, "ok": r.ok, "leidos": sum(r.leidos.values()), "nuevos": nuevos,
                            "cambiados": cambiados, "error": r.error})
        criterios, avisos = cargar_criterios(con)
        reevaluar_todo(con, criterios, ahora)
        por_resumir = [_para_ia(f) for f in abiertos(con, ahora) if f["ia"] is None]
        return ResumenCorrida(fuentes, por_resumir, avisos)
