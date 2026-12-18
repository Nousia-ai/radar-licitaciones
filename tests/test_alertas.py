import re
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from radar.alertas import confirmar_envio, guardar_ia, preparar
from radar.almacen import guardar
from radar.config import TZ
from radar.corrida import ejecutar
from radar.filtro import cargar_criterios, reevaluar_todo
from radar.fuentes.comprasmx import leer_csv
from tests.conftest import DATOS, respuesta
from tests.test_corrida import portales

T1 = datetime(2026, 12, 17, 7, 0, tzinfo=TZ)
T2 = T1 + timedelta(hours=11)
MUESTRA = {c.numero: c for c in leer_csv(DATOS / "comprasmx_muestra.csv")}
CECYTE = MUESTRA["LA-72-007-913019984-N-6-2026"]


def cargar(con, concursos, ahora=T1):
    guardar(con, concursos, ahora)
    reevaluar_todo(con, cargar_criterios(con)[0], ahora)


def enviar(con, ahora, semanal=False):
    a = preparar(con, ahora, semanal)
    if a["enviar"]:
        confirmar_envio(con, a["alerta_id"], ahora)
    return a


def test_un_concurso(con):
    cargar(con, [CECYTE])
    a = preparar(con, T1, False)
    assert a["enviar"] and a["asunto"] == "1 licitación nueva para SOECIC, cierra el 21 de diciembre"
    assert "11 de diciembre, 11:30 (ya pasó)" in a["html"] and "21 de diciembre, 13:30" in a["html"]
    assert "HIDALGO" in a["html"] and CECYTE.url in a["html"]


def test_primera_corrida_solo_abiertos_y_con_tiempo(con):
    cargar(con, MUESTRA.values())
    a = preparar(con, T1, False)
    # COBAEH abre en 1 día y AICM hoy: ya no da tiempo
    assert a["asunto"] == "2 licitaciones nuevas para SOECIC, la primera cierra el 21 de diciembre"
    assert "COBAEH" not in a["html"]


def test_no_repite_tras_confirmar(con):
    cargar(con, [CECYTE])
    assert enviar(con, T1)["enviar"]
    assert preparar(con, T2, False) == {"enviar": False, "alerta_id": None, "asunto": "", "html": ""}


def test_sin_confirmar_se_reintenta(con):
    cargar(con, [CECYTE])
    preparar(con, T1, False)
    assert preparar(con, T2, False)["enviar"]


def test_confirmar_una_alerta_inexistente(con):
    with pytest.raises(LookupError):
        confirmar_envio(con, 99, T1)


def test_cambio_de_fecha_avisa_una_sola_vez(con):
    cargar(con, [CECYTE])
    enviar(con, T1)
    cargar(con, [replace(CECYTE, apertura=CECYTE.apertura + timedelta(days=2))], T2)
    a = enviar(con, T2)
    assert a["asunto"] == "Cambió 1 licitación que ya te había avisado"
    assert "21 de diciembre, 13:30" in a["html"] and "23 de diciembre, 13:30" in a["html"]
    assert not preparar(con, T2 + timedelta(hours=13), False)["enviar"]


def test_cancelacion_avisa_y_avance_normal_no(con):
    cargar(con, [CECYTE])
    enviar(con, T1)
    cargar(con, [replace(CECYTE, estatus="EN APERTURA")], T2)
    assert not preparar(con, T2, False)["enviar"]
    cargar(con, [replace(CECYTE, estatus="CANCELADO")], T2 + timedelta(hours=1))
    a = preparar(con, T2 + timedelta(hours=1), False)
    assert a["enviar"] and "CANCELADO" in a["html"]


def test_criterio_nuevo_rescata_concurso_guardado(con):
    ejecutar(con, T1, portales())
    enviar(con, T1)
    con.execute("update criterios set valor = '216, 271, 274, 275, 358' where nombre = 'partidas'")
    ejecutar(con, T2, portales())
    a = preparar(con, T2, False)
    assert a["enviar"] and "SERVICIO INTEGRAL DE LIMPIEZA" in a["html"]


def test_falla_de_fuente_se_avisa_y_no_se_repite_en_24_horas(con):
    caido = {"_2026.csv": respuesta("x", 503)}
    ejecutar(con, T1, portales(**caido))
    a = enviar(con, T1)
    assert a["asunto"] == "El radar no pudo revisar ComprasMX" and "503" in a["html"]
    ejecutar(con, T2, portales(**caido))
    assert not preparar(con, T2, False)["enviar"]
    dia_siguiente = T1 + timedelta(days=1)
    ejecutar(con, dia_siguiente, portales(**caido))
    assert preparar(con, dia_siguiente, False)["enviar"]


def test_criterio_mal_escrito_se_avisa(con):
    cargar_criterios(con)
    con.execute("update criterios set valor = '' where nombre = 'partidas'")
    a = preparar(con, T1, False)
    assert a["enviar"] and "partidas" in a["html"]


def test_semanal_sin_concursos(con):
    a = preparar(con, T1, True)
    assert a["enviar"] and a["asunto"] == "Resumen semanal: no hay licitaciones abiertas"


def test_semanal_lista_todo_lo_abierto_aunque_ya_se_aviso(con):
    cargar(con, MUESTRA.values())
    enviar(con, T1)
    a = preparar(con, T1, True)
    assert a["asunto"] == "Resumen semanal: 4 licitaciones abiertas para SOECIC"


def test_sin_ia_si_envia_y_con_ia_la_muestra(con):
    cargar(con, [CECYTE])
    assert "confirmar en bases" in preparar(con, T1, False)["html"].lower()
    i = con.execute("select id from concursos").fetchone()[0]
    guardar_ia(con, i, {"resumen": "Compra de insumos", "productos": ["cloro"], "por_que": "Es su giro", "confirmar": ["cantidades"]})
    h = preparar(con, T1, False)["html"]
    assert all(x in h for x in ("Compra de insumos", "cloro", "Es su giro", "cantidades"))


def test_escapa_html_y_enlaces_raros(con):
    cargar(con, [replace(CECYTE, titulo="<script>alert(1)</script> limpieza", url="javascript:alert(1)")])
    h = preparar(con, T1, False)["html"]
    assert "<script" not in h and "javascript:" not in h


def test_revisar_va_despues_de_coincide(con):
    dudoso = replace(CECYTE, clave="z", titulo="COMPRA DE JARCERÍA", partidas=("24901",), apertura=CECYTE.apertura - timedelta(hours=2))
    cargar(con, [dudoso, CECYTE])
    h = preparar(con, T1, False)["html"]
    assert h.index("MATERIAL DE LIMPIEZA") < h.index("Por revisar") < h.index("COMPRA DE JARCERÍA")


def test_senado_muestra_limite_de_bases(con):
    s = replace(CECYTE, fuente="senado", clave="SEN/1", limite_bases=date(2026, 12, 18))
    cargar(con, [s])
    a = preparar(con, T1, False)
    assert a["asunto"].endswith("cierra el 18 de diciembre")
    assert re.search(r"comprar bases.{0,40}18 de diciembre", a["html"], re.I | re.S)


def test_reactivacion_avisa(con):
    cargar(con, [CECYTE])
    enviar(con, T1)
    cargar(con, [replace(CECYTE, estatus="SUSPENDIDO")], T2)
    enviar(con, T2)
    t3 = T2 + timedelta(hours=13)
    cargar(con, [CECYTE], t3)
    a = preparar(con, t3, False)
    assert a["enviar"] and "SUSPENDIDO → VIGENTE" in a["html"]


def test_no_se_prepara_una_alerta_durante_una_corrida(con):
    import os

    import psycopg

    from radar.corrida import CorridaEnCurso

    with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as otra:
        otra.execute("select pg_advisory_lock(7216)")
        with pytest.raises(CorridaEnCurso):
            preparar(con, T1, False)


def test_hora_desconocida_no_se_inventa(con):
    from radar.fuentes.dof import _fecha_hora

    s = replace(CECYTE, fuente="senado", clave="SEN/1", apertura=_fecha_hora("21 de diciembre de 2026"))
    cargar(con, [s])
    h = preparar(con, T1, False)["html"]
    assert "21 de diciembre, hora por confirmar en bases" in h and "23:59" not in h


def test_avisa_si_hace_mas_de_un_dia_que_no_revisa(con):
    ejecutar(con, T1, portales())
    enviar(con, T1)
    a = preparar(con, T1 + timedelta(days=3), True)
    assert "más de un día" in a["html"] and "sigue funcionando" not in a["html"]


def test_semanal_no_dice_que_funciona_si_hay_una_fuente_caida(con):
    ejecutar(con, T1, portales(**{"_2026.csv": respuesta("x", 503)}))
    enviar(con, T1)
    assert "sigue funcionando" not in preparar(con, T1 + timedelta(hours=1), True)["html"]


def test_asunto_menciona_la_falla_aunque_haya_nuevas(con):
    cargar(con, [CECYTE])
    ejecutar(con, T1, portales(**{"_2026.csv": respuesta("x", 503)}))
    assert preparar(con, T1, False)["asunto"].endswith("(falta revisar ComprasMX)")


def test_aviso_de_publicacion_rara_sale_una_vez(con):
    lista = (DATOS / "dof_lista_24-11-2026.json").read_text()
    c = {"dof/sidof/notas": respuesta(lista), "docFuente": respuesta("<p>otro formato</p>")}
    ejecutar(con, T1, portales(**c))
    a = enviar(con, T1)
    assert a["html"].count("5804858") == 1
    ejecutar(con, T1 + timedelta(days=2), portales(**c))
    assert not preparar(con, T1 + timedelta(days=2), False)["enviar"]
