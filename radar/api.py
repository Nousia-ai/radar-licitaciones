import hmac
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from radar import alertas
from radar.config import TZ, variable
from radar.corrida import CorridaEnCurso, ejecutar
from radar.db import conectar, crear_esquema


def nuevo_cliente() -> httpx.Client:
    return httpx.Client(follow_redirects=True, headers={"User-Agent": "Radar-SOECIC/1.0"})


def conexion():
    with conectar(variable("DATABASE_URL")) as con:
        yield con


def exigir_token(x_radar_token: Annotated[str, Header()] = ""):
    if not hmac.compare_digest(x_radar_token.encode(), variable("RADAR_TOKEN").encode()):
        raise HTTPException(401, "Token inválido")


@asynccontextmanager
async def ciclo(_: FastAPI):
    variable("RADAR_TOKEN")
    with conectar(variable("DATABASE_URL")) as con:
        crear_esquema(con)
    yield


app = FastAPI(title="Radar de licitaciones SOECIC", lifespan=ciclo, docs_url=None, redoc_url=None, openapi_url=None)
Con = Annotated[Any, Depends(conexion)]
PROTEGIDO = [Depends(exigir_token)]


class Lectura(BaseModel):
    resumen: str = Field(max_length=600)
    productos: list[str] = Field(default=[], max_length=20)
    por_que: str = Field(default="", max_length=600)
    confirmar: list[str] = Field(default=[], max_length=15)


def ahora() -> datetime:
    return datetime.now(TZ)


@app.get("/salud")
def salud(con: Con):
    con.execute("select 1")
    return {"ok": True}


@app.post("/corridas", dependencies=PROTEGIDO)
def correr(con: Con):
    try:
        with nuevo_cliente() as cliente:
            return asdict(ejecutar(con, ahora(), cliente))
    except CorridaEnCurso:
        raise HTTPException(409, "Ya hay una corrida en curso") from None


@app.put("/concursos/{concurso_id}/ia", dependencies=PROTEGIDO)
def ia(concurso_id: int, lectura: Lectura, con: Con):
    try:
        alertas.guardar_ia(con, concurso_id, lectura.model_dump())
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    return {"ok": True}


@app.delete("/concursos/{concurso_id}/ia", dependencies=PROTEGIDO)
def borrar_ia(concurso_id: int, con: Con):
    """Quita la lectura para que la siguiente corrida la vuelva a pedir."""
    if con.execute("update evaluaciones set ia = null where concurso_id = %s", (concurso_id,)).rowcount == 0:
        raise HTTPException(404, f"No existe el concurso {concurso_id}")
    return {"ok": True}


@app.post("/alertas", dependencies=PROTEGIDO)
def preparar(con: Con, semanal: bool = False):
    try:
        return alertas.preparar(con, ahora(), semanal)
    except CorridaEnCurso:
        raise HTTPException(409, "Hay una corrida en curso; intenta en unos minutos") from None


@app.post("/alertas/{alerta_id}/enviada", dependencies=PROTEGIDO)
def enviada(alerta_id: int, con: Con):
    try:
        alertas.confirmar_envio(con, alerta_id, ahora())
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    return {"ok": True}


@app.get("/conteos", dependencies=PROTEGIDO)
def conteos(con: Con):
    """Solo lectura: para revisar a mano qué tiene la base."""
    def filas(sql):
        cur = con.execute(sql)
        nombres = [c.name for c in cur.description]
        return [dict(zip(nombres, f)) for f in cur.fetchall()]

    return {
        "por_resultado": filas(
            "select c.fuente, extract(year from coalesce(c.publicado, c.primera_vez))::int as anio, "
            "e.resultado, count(*)::int as total from evaluaciones e join concursos c on c.id = e.concurso_id "
            "group by 1, 2, 3 order by 1, 2, 3"
        ),
        "fuera_de_comprasmx": filas(
            "select c.fuente, c.numero, c.titulo, e.resultado, c.apertura, c.limite_bases from concursos c "
            "left join evaluaciones e on e.concurso_id = c.id where c.fuente <> 'comprasmx' "
            "order by c.primera_vez desc limit 50"
        ),
        "ultimas_corridas": filas(
            "select distinct on (fuente) fuente, inicio, fin, ok, error from corridas order by fuente, inicio desc"
        ),
    }
