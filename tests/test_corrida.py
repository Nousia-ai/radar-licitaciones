import json
from datetime import datetime, timedelta

import psycopg
import pytest

from radar.config import TZ
from radar.corrida import CorridaEnCurso, ejecutar
from tests.conftest import DATOS, cliente, respuesta

T1 = datetime(2026, 12, 17, 7, 0, tzinfo=TZ)
CSV = (DATOS / "comprasmx_muestra.csv").read_bytes()
VACIO = (DATOS / "senado_vacio.html").read_text()
LISTA_VACIA = '{"messageCode":200,"NotasMatutinas":[],"NotasVespertinas":[],"NotasExtraordinarias":[]}'


def portales(**cambios):
    rutas = {"_2026.csv": respuesta(CSV), "senado.gob.mx": respuesta(VACIO), "dof/sidof/notas": respuesta(LISTA_VACIA)}
    rutas.update(cambios)
    return cliente(rutas)


def test_corrida_completa(con):
    r = ejecutar(con, T1, portales())
    assert [(f["fuente"], f["ok"]) for f in r.fuentes] == [("comprasmx", True), ("senado", True), ("dof", True)]
    assert con.execute("select count(*) from concursos").fetchone() == (9,)
    # abiertos y relevantes: COBAEH, CECyTE, IMSS y AICM (abre ese mismo día a las 11)
    assert len(r.por_resumir) == 4
    assert {"id", "titulo", "descripcion", "institucion", "apertura"} <= set(r.por_resumir[0])
    json.dumps(r.por_resumir)


def test_una_fuente_falla_y_las_otras_siguen(con):
    r = ejecutar(con, T1, portales(**{"_2026.csv": respuesta("caído", 503)}))
    assert [f["ok"] for f in r.fuentes] == [False, True, True]
    assert "503" in r.fuentes[0]["error"]


def test_error_inesperado_en_una_fuente_no_detiene_la_corrida(con, monkeypatch):
    monkeypatch.setattr("radar.corrida.senado.extraer", lambda *a: 1 / 0)
    r = ejecutar(con, T1, portales())
    assert [f["ok"] for f in r.fuentes] == [True, False, True]


def test_dof_retoma_desde_su_ultima_corrida_buena(con, monkeypatch):
    pedidos = []
    from radar.fuentes import dof

    real = dof.extraer
    monkeypatch.setattr("radar.corrida.dof.extraer", lambda d, h, c: pedidos.append((d, h)) or real(d, h, c))
    ejecutar(con, T1, portales())
    ejecutar(con, T1 + timedelta(days=3), portales())
    assert (pedidos[0][1] - pedidos[0][0]).days == 30
    assert pedidos[1][0] == T1.date()


def test_la_pagina_del_senado_no_pisa_lo_del_diario_oficial(con):
    nota = (DATOS / "dof_5804858.html").read_text()
    lista = (DATOS / "dof_lista_24-11-2026.json").read_text()
    pagina = "<main><p>SEN/DGRMSG/L013/2027 Descargar bases aquí</p></main>"
    t = datetime(2026, 11, 24, 7, 0, tzinfo=TZ)
    c = portales(**{"senado.gob.mx": respuesta(pagina), "notas/24-11-2026": respuesta(lista), "docFuente": respuesta(nota)})
    c = cliente({"_2026.csv": respuesta(CSV), "senado.gob.mx": respuesta(pagina), "notas/24-11-2026": respuesta(lista),
                 "docFuente": respuesta(nota), "dof/sidof/notas": respuesta(LISTA_VACIA)})
    ejecutar(con, t, c)
    ejecutar(con, t + timedelta(days=2), c)
    titulo = con.execute("select titulo from concursos where numero = 'SEN/DGRMSG/L013/2027'").fetchone()[0]
    assert titulo.startswith("Suministro de materiales de limpieza")


def test_corridas_simultaneas(con):
    import os

    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as otra:
        otra.execute("select pg_advisory_lock(7216)")
        with pytest.raises(CorridaEnCurso):
            ejecutar(con, T1, portales())
