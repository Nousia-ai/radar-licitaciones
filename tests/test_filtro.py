from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from radar.almacen import guardar
from radar.config import TZ
from radar.filtro import cargar_criterios, esta_abierto, evaluar, reevaluar_todo
from radar.fuentes.comprasmx import leer_csv
from radar.modelos import Concurso
from tests.conftest import DATOS

MUESTRA = {c.numero: c for c in leer_csv(DATOS / "comprasmx_muestra.csv")}
BASE = MUESTRA["LA-72-007-913019984-N-6-2026"]
AHORA = datetime(2026, 12, 17, 7, 0, tzinfo=TZ)


@pytest.fixture
def cr(con):
    return cargar_criterios(con)[0]


def senado(titulo):
    return Concurso(fuente="senado", clave="x", numero="x", titulo=titulo, estatus="VIGENTE")


@pytest.mark.parametrize("numero,esperado", [
    ("LA-72-007-913019984-N-6-2026", "COINCIDE"),  # material de limpieza, 21601
    ("LA-50-GYR-050GYR120-N-29-2026", "COINCIDE"),  # ropa contractual, 27101
    ("LA-13-KDN-013KDN001-N-399-2026", "COINCIDE"),  # uniformes "de mantenimiento"
    ("LA-12-512-012000991-N-2-2027", "DESCARTADO"),  # servicio integral de limpieza, 35801
    ("LA-74-069-915083928-N-2-2027", "DESCARTADO"),  # servicio de limpieza, 35801
    ("PC-2026-00001676", "DESCARTADO"),  # proyecto de convocatoria
    ("AA-06-KCZ-006KCZ004-N-3-2026", "DESCARTADO"),  # adjudicación directa
])
def test_casos_reales(cr, numero, esperado):
    assert evaluar(MUESTRA[numero], cr)[0] == esperado


def test_partida_en_segunda_posicion(cr):
    assert evaluar(replace(BASE, partidas=("25401", "21601")), cr)[0] == "COINCIDE"


def test_otro_estado(cr):
    assert evaluar(replace(BASE, estado="VERACRUZ DE IGNACIO DE LA LLAVE"), cr)[0] == "DESCARTADO"


def test_solo_palabra_clave_va_a_revisar(cr):
    c = replace(BASE, partidas=("24901",), titulo="COMPRA DE JARCERÍA", descripcion="")
    assert evaluar(c, cr) == ("REVISAR", "menciona jarcería")


def test_palabra_completa(cr):
    c = replace(BASE, partidas=("24901",), titulo="SEMIBLANCOS", descripcion="")
    assert evaluar(c, cr)[0] == "DESCARTADO"


def test_senado(cr):
    assert evaluar(senado("Suministro de materiales de limpieza"), cr)[0] == "COINCIDE"
    assert evaluar(senado("Mantenimiento de equipos HVAC, incluye limpieza de ductos"), cr)[0] == "DESCARTADO"
    assert evaluar(replace(senado("Insumos de cafetería"), descripcion="Café y azúcar"), cr)[0] == "DESCARTADO"


def test_abierto():
    assert esta_abierto(BASE, AHORA)
    assert esta_abierto(replace(BASE, apertura=None), AHORA)
    assert esta_abierto(replace(BASE, estatus="EN REPREGUNTAS"), AHORA)
    assert not esta_abierto(replace(BASE, apertura=AHORA - timedelta(hours=1)), AHORA)  # "VIGENTE" ya vencido
    assert not esta_abierto(replace(BASE, estatus="CANCELADO"), AHORA)


def test_sin_apertura_no_queda_abierto_para_siempre():
    c = replace(BASE, apertura=None, publicado=AHORA - timedelta(days=46))
    assert not esta_abierto(c, AHORA)


def test_estados_con_otros_nombres(con):
    con.execute("update criterios set valor = 'CDMX, Estado de México, edomex' where nombre = 'estados'")
    cr, avisos = cargar_criterios(con)
    assert cr.estados == {"CIUDAD DE MEXICO", "MEXICO"} and avisos == []


def test_estado_mal_escrito_avisa(con):
    con.execute("update criterios set valor = 'Puebla, Tlascala' where nombre = 'estados'")
    cr, avisos = cargar_criterios(con)
    assert len(cr.estados) == 7 and "Tlascala" in avisos[0]


def test_criterios_iniciales(con):
    cr, avisos = cargar_criterios(con)
    assert cr.partidas == ("216", "271", "274", "275") and cr.dias_minimos == 3
    assert cr.estados == {"CIUDAD DE MEXICO", "MEXICO", "PUEBLA", "TLAXCALA", "HIDALGO", "MORELOS", "QUERETARO"}
    assert avisos == []


@pytest.mark.parametrize("nombre,malo", [("partidas", " "), ("partidas", "limpieza"), ("dias_minimos", "tres")])
def test_criterio_invalido_usa_el_ultimo_valido(con, nombre, malo):
    cargar_criterios(con)
    con.execute("update criterios set valor = %s where nombre = %s", (malo, nombre))
    cr, avisos = cargar_criterios(con)
    assert cr.partidas == ("216", "271", "274", "275") and cr.dias_minimos == 3
    assert len(avisos) == 1 and nombre in avisos[0]


def test_cambio_valido_se_recuerda(con):
    con.execute("update criterios set valor = '216' where nombre = 'partidas'")
    assert cargar_criterios(con)[0].partidas == ("216",)
    con.execute("update criterios set valor = '' where nombre = 'partidas'")
    assert cargar_criterios(con)[0].partidas == ("216",)


def test_exclusiones_y_partidas_excluidas_pueden_quedar_vacias(con):
    con.execute("update criterios set valor = '' where nombre in ('exclusiones', 'partidas_excluidas')")
    cr, avisos = cargar_criterios(con)
    assert cr.exclusiones == () and cr.partidas_excluidas == () and avisos == []


def test_fila_de_criterio_borrada_avisa(con):
    con.execute("delete from criterios where nombre = 'palabras'")
    cr, avisos = cargar_criterios(con)
    assert "limpieza" in cr.palabras and "palabras" in avisos[0]


def test_reevaluar_todo_conserva_el_resumen_de_ia(con, cr):
    guardar(con, MUESTRA.values(), AHORA)
    reevaluar_todo(con, cr, AHORA)
    n = con.execute("select count(*) from evaluaciones where resultado = 'COINCIDE'").fetchone()[0]
    assert n == 4
    con.execute("""update evaluaciones set ia = '{"resumen": "x"}' where resultado = 'COINCIDE'""")
    reevaluar_todo(con, replace(cr, partidas=("216",)), AHORA)
    assert con.execute("select count(*), count(ia) from evaluaciones where resultado = 'COINCIDE'").fetchone() == (2, 2)


def test_servicio_integral_en_el_senado(cr):
    assert evaluar(senado("Servicio integral de limpieza de inmuebles"), cr)[0] == "DESCARTADO"


def test_cerrado_si_ya_no_venden_bases():
    from datetime import date

    c = replace(BASE, limite_bases=date(2026, 12, 16))
    assert not esta_abierto(c, AHORA)
    assert esta_abierto(replace(c, limite_bases=date(2026, 12, 17)), AHORA)


def test_tipo_mal_escrito_avisa(con):
    cargar_criterios(con)
    con.execute("update criterios set valor = 'Licitacion publca' where nombre = 'tipos'")
    cr, avisos = cargar_criterios(con)
    assert cr.tipos == {"LICITACION PUBLICA"} and "publca" in avisos[0]


@pytest.mark.parametrize("malo", ["9999999999", "300"])
def test_dias_minimos_fuera_de_rango(con, malo):
    con.execute("update criterios set valor = %s where nombre = 'dias_minimos'", (malo,))
    cr, avisos = cargar_criterios(con)
    assert cr.dias_minimos == 3 and len(avisos) == 1


def test_valor_y_ultimo_valido_vacios_usan_el_inicial(con):
    con.execute("update criterios set valor = '', ultimo_valido = '' where nombre = 'partidas'")
    cr, avisos = cargar_criterios(con)
    assert cr.partidas == ("216", "271", "274", "275") and len(avisos) == 1


def test_senado_sin_detalle_va_a_revisar(cr):
    assert evaluar(senado("Descargar bases aquí"), cr)[0] == "REVISAR"
    assert evaluar(senado("Mantenimiento a elevadores"), cr)[0] == "DESCARTADO"
