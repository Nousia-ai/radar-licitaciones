from collections.abc import Iterable
from dataclasses import astuple, dataclass, fields
from datetime import datetime

from psycopg import Connection

from radar.modelos import Concurso

COLS = [f.name for f in fields(Concurso)]
VIGILADOS = ["estatus", "aclaraciones", "apertura", "fallo", "limite_bases"]
FECHAS = {"publicado", "aclaraciones", "apertura", "fallo", "limite_bases"}


@dataclass
class ResumenGuardado:
    nuevos: int
    cambiados: int
    total: int


def _valor(col: str) -> str:
    """En el Senado dos orígenes describen el mismo concurso: un dato vacío no borra el que ya se tenía."""
    if col in ("fuente", "clave"):
        return f"excluded.{col}"
    vacio = "excluded.{c} is null" if col in FECHAS else ("excluded.{c} = '{{}}'" if col == "partidas" else "excluded.{c} = ''")
    return f"case when excluded.fuente = 'senado' and {vacio.format(c=col)} then concursos.{col} else excluded.{col} end"


def _texto(alias: str, col: str) -> str:
    if col in FECHAS and col != "limite_bases":
        return f"to_char({alias}.{col} at time zone 'America/Mexico_City', 'YYYY-MM-DD HH24:MI')"
    return f"{alias}.{col}::text"


def guardar(con: Connection, concursos: Iterable[Concurso], ahora: datetime) -> ResumenGuardado:
    lista = ", ".join(COLS)
    with con.transaction(), con.cursor() as cur:
        cur.execute("drop table if exists lote")
        cur.execute(f"create temp table lote on commit drop as select 0::bigint n, {lista} from concursos limit 0")
        with cur.copy(f"copy lote (n, {lista}) from stdin") as copia:
            for n, c in enumerate(concursos):
                copia.write_row((n, *(list(v) if isinstance(v, tuple) else v for v in astuple(c))))
        cur.execute("delete from lote a using (select fuente, clave, max(n) n from lote group by 1, 2) b "
                    "where a.fuente = b.fuente and a.clave = b.clave and a.n < b.n")
        total = cur.execute("select count(*) from lote").fetchone()[0]
        nuevos = cur.execute(
            "select count(*) from lote l where not exists "
            "(select 1 from concursos c where c.fuente = l.fuente and c.clave = l.clave)"
        ).fetchone()[0]
        cur.execute(f"create temp table antes on commit drop as select c.id, {', '.join('c.' + v for v in VIGILADOS)} "
                    "from concursos c join lote l using (fuente, clave)")
        cur.execute(
            f"insert into concursos ({lista}, primera_vez, ultima_vez) select {lista}, %s, %s from lote "
            f"on conflict (fuente, clave) do update set {', '.join(f'{c} = {_valor(c)}' for c in COLS)}, "
            "ultima_vez = excluded.ultima_vez",
            (ahora, ahora),
        )
        for v in VIGILADOS:
            cur.execute(
                f"insert into cambios (concurso_id, campo, antes, despues, detectado) "
                f"select a.id, %s, {_texto('a', v)}, {_texto('c', v)}, %s from antes a join concursos c using (id) "
                f"where a.{v} is distinct from c.{v}",
                (v, ahora),
            )
        cambiados = cur.execute("select count(distinct concurso_id) from cambios where detectado = %s", (ahora,)).fetchone()[0]
        cur.execute("drop table antes; drop table lote")
    return ResumenGuardado(nuevos, cambiados, total)


def leidos_previos(con: Connection, fuente: str) -> dict[int, int]:
    """Último conteo aceptado de cada año. Solo se registran los archivos que pasaron la validación."""
    previos: dict[int, int] = {}
    for (leidos,) in con.execute("select leidos from corridas where fuente = %s order by inicio desc, id desc limit 400", (fuente,)):
        for anio, n in leidos.items():
            previos.setdefault(int(anio), n)
    return previos
