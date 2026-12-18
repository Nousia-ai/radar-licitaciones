import time
from dataclasses import replace
from datetime import datetime, timedelta

from radar.almacen import guardar, leidos_previos
from radar.config import TZ
from radar.fuentes.comprasmx import leer_csv
from tests.conftest import DATOS

MUESTRA = list(leer_csv(DATOS / "comprasmx_muestra.csv"))
C = MUESTRA[1]
T1 = datetime(2026, 12, 17, 7, 0, tzinfo=TZ)
T2 = T1 + timedelta(hours=11)


def test_guardar_dos_veces_no_duplica(con):
    assert guardar(con, MUESTRA, T1).nuevos == 9
    r = guardar(con, MUESTRA, T2)
    assert (r.nuevos, r.cambiados, r.total) == (0, 0, 9)


def test_registra_cambio_de_apertura(con):
    guardar(con, [C], T1)
    r = guardar(con, [replace(C, apertura=C.apertura + timedelta(days=2))], T2)
    assert r.cambiados == 1
    assert con.execute("select campo, antes, despues from cambios").fetchall() == [
        ("apertura", "2026-12-21 13:30", "2026-12-23 13:30")
    ]


def test_clave_repetida_en_el_mismo_lote_gana_la_ultima(con):
    guardar(con, [C, replace(C, estatus="CANCELADO")], T1)
    assert con.execute("select estatus from concursos").fetchall() == [("CANCELADO",)]


def test_dato_que_desaparece_no_borra_el_anterior_en_senado(con):
    # La página del Senado trae menos datos que el Diario Oficial para el mismo número.
    s = replace(C, fuente="senado", clave="SEN/DGRMSG/L013/2027")
    guardar(con, [s], T1)
    guardar(con, [replace(s, apertura=None, descripcion="")], T2)
    assert con.execute("select apertura is not null, descripcion <> '' from concursos").fetchone() == (True, True)
    assert con.execute("select count(*) from cambios").fetchone() == (0,)


def test_leidos_previos_toma_el_ultimo_dato_de_cada_anio(con):
    con.execute(
        "insert into corridas(inicio, fin, fuente, ok, leidos) values "
        "(%s,%s,'comprasmx',true,'{\"2026\": 100}'), (%s,%s,'comprasmx',false,'{\"2027\": 3}')",
        (T1, T1, T2, T2),
    )
    assert leidos_previos(con, "comprasmx") == {2026: 100, 2027: 3}


def test_volumen_real_en_menos_de_un_minuto(con):
    lote = (replace(C, clave=f"k{i}") for i in range(95_000))
    t = time.monotonic()
    assert guardar(con, lote, T1).nuevos == 95_000
    assert time.monotonic() - t < 60
