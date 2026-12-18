import json
from datetime import date

from radar.fuentes import dof
from tests.conftest import DATOS, cliente, respuesta

LISTA = json.loads((DATOS / "dof_lista_24-11-2026.json").read_text())
N58 = (DATOS / "dof_5804858.html").read_text()
N83 = (DATOS / "dof_5807083.html").read_text()
N14 = (DATOS / "dof_5794614.html").read_text()
VACIA = respuesta('{"messageCode":200,"NotasMatutinas":[],"NotasVespertinas":[],"NotasExtraordinarias":[]}')


def por_numero(html):
    return {c.numero: c for c in dof.leer_nota(html, 1, date(2026, 11, 24))}


def test_lista():
    assert dof.notas_senado(LISTA) == [5804858]


def test_convocatoria_multiple():
    cs = por_numero(N58)
    assert set(cs) == {f"SEN/DGRMSG/L{n}/2027" for n in ("011", "012", "013")}
    c = cs["SEN/DGRMSG/L013/2027"]
    assert c.titulo == "Suministro de materiales de limpieza, ejercicio 2027 (Partidas 1 a 6)."
    assert c.limite_bases == date(2026, 11, 30)
    assert c.aclaraciones.isoformat() == "2026-12-02T17:30:00-06:00"
    assert c.apertura.isoformat() == "2026-12-07T12:00:00-06:00"
    assert c.fallo.isoformat() == "2026-12-15T12:30:00-06:00"
    assert "Jarciería" in c.descripcion and "Café" not in c.descripcion
    assert c.fuente == "senado" and c.clave == c.numero and c.estatus == "VIGENTE"
    assert c.publicado.date() == date(2026, 11, 24)


def test_fecha_sin_de_antes_del_anio():
    assert por_numero(N58)["SEN/DGRMSG/L012/2027"].apertura.isoformat() == "2026-12-09T11:30:00-06:00"


def test_hora_partida_por_negritas():
    cs = por_numero(N83)
    assert cs["SEN/DGRMSG/L022/2027"].apertura.isoformat() == "2026-12-16T09:30:00-06:00"
    assert cs["SEN/DGRMSG/L025/2027"].aclaraciones.isoformat() == "2026-12-14T18:30:00-06:00"


def test_convocatoria_individual():
    (c,) = dof.leer_nota(N14, 5794614, date(2026, 7, 23))
    assert c.numero == "SEN/DGRMSG/L054/2026"
    assert c.titulo.startswith("Adquisición, instalación y puesta en operación")
    assert c.apertura.isoformat() == "2026-08-07T11:00:00-06:00" and c.limite_bases == date(2026, 7, 29)
    assert c.url.endswith("/5794614")


def test_fecha_ilegible_no_pierde_el_concurso():
    c = por_numero(N58.replace("07 de diciembre de 2026</b>\n<p><b>12:00", "por definir</b>\n<p><b>12:00"))["SEN/DGRMSG/L013/2027"]
    assert c.apertura is None and c.limite_bases == date(2026, 11, 30)


def test_extraer_rango():
    c = cliente({"notas/24-11-2026": respuesta(json.dumps(LISTA)), "docFuente/5804858": respuesta(N58),
                 "notas/25-11-2026": VACIA})
    r = dof.extraer(date(2026, 11, 24), date(2026, 11, 25), c)
    assert r.ok and r.fuente == "dof" and len(r.concursos) == 3


def test_extraer_avisa_si_no_responde():
    assert not dof.extraer(date(2026, 11, 24), date(2026, 11, 24), cliente({})).ok


def test_nota_del_senado_sin_licitaciones_reconocibles_avisa():
    c = cliente({"notas/24-11-2026": respuesta(json.dumps(LISTA)), "docFuente/5804858": respuesta("<p>otro formato</p>")})
    r = dof.extraer(date(2026, 11, 24), date(2026, 11, 24), c)
    assert r.ok and "5804858" in r.avisos[0]


def test_una_nota_rara_no_pierde_las_demas():
    lista = {**LISTA, "NotasVespertinas": [{"codNota": 99, "titulo": "CAMARA DE SENADORES - REF:1"}]}
    c = cliente({"notas/24-11-2026": respuesta(json.dumps(lista)), "docFuente/5804858": respuesta(N58),
                 "docFuente/99": respuesta("<p>otro formato</p>")})
    r = dof.extraer(date(2026, 11, 24), date(2026, 11, 24), c)
    assert r.ok and len(r.concursos) == 3 and "/99" in r.avisos[0]


def test_error_con_codigo_200_es_falla():
    c = cliente({"notas/24-11-2026": respuesta('{"messageCode":500,"response":"ERROR"}')})
    assert not dof.extraer(date(2026, 11, 24), date(2026, 11, 24), c).ok


def test_fin_de_semana_sin_edicion_no_es_falla():
    c = cliente({"notas/22-11-2026": respuesta('{"messageCode":404,"response":"Sin datos"}')})
    assert dof.extraer(date(2026, 11, 22), date(2026, 11, 22), c).ok


def test_un_dia_malo_no_bloquea_los_siguientes():
    c = cliente({"notas/24-11-2026": respuesta(json.dumps(LISTA)), "docFuente/5804858": respuesta(N58)})
    r = dof.extraer(date(2026, 11, 23), date(2026, 11, 24), c)
    assert not r.ok and len(r.concursos) == 3 and "23/11/2026" in r.error


def test_aviso_de_fallo_no_es_licitacion_nueva():
    nota = "<p>CAMARA DE SENADORES</p><p>FALLO de la Licitación No. SEN/DGRMSG/L013/2027: materiales de limpieza</p>"
    c = cliente({"notas/24-11-2026": respuesta(json.dumps(LISTA)), "docFuente": respuesta(nota)})
    r = dof.extraer(date(2026, 11, 24), date(2026, 11, 24), c)
    assert r.concursos == [] and "5804858" in r.avisos[0]


def test_formatos_de_hora():
    for texto in ("12.00 horas", "12 horas", "12:00 hrs."):
        assert dof._fecha_hora(f"07 de diciembre de 2026 {texto}").strftime("%H:%M") == "12:00"
