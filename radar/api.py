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
