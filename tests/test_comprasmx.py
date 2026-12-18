from datetime import date, datetime

import pytest

from radar.config import TZ
from radar.fuentes.comprasmx import anios_a_leer, extraer, leer_csv
from radar.normaliza import fecha_hora, sin_acentos
from tests.conftest import DATOS, cliente, respuesta

MUESTRA = DATOS / "comprasmx_muestra.csv"
BYTES = MUESTRA.read_bytes()
HOY = date(2026, 12, 17)
NO_EXISTE = respuesta('{"success":false,"error":"Archivo no localizado."}', 400)


def test_sin_acentos():
    assert sin_acentos("  Papel  Higiénico ") == "PAPEL HIGIENICO"


def test_fecha_hora():
    assert fecha_hora("2026-12-21 13:30:00") == datetime(2026, 12, 21, 13, 30, tzinfo=TZ)
    assert fecha_hora("") is None and fecha_hora("basura") is None


def test_anios():
    assert anios_a_leer(HOY) == [2026]
    assert anios_a_leer(date(2027, 1, 5)) == [2026, 2027]


def test_lee_fila_real():
    c = {x.numero: x for x in leer_csv(MUESTRA)}["LA-72-007-913019984-N-6-2026"]
    assert c.fuente == "comprasmx"
    assert c.clave == "E-2026-00125381|LA-72-007-913019984-N-6-2026"
    assert c.estado == "HIDALGO" and c.partidas == ("21601",)
    assert c.institucion.startswith("COLEGIO DE ESTUDIOS CIENTÍFICOS")
    assert c.apertura.isoformat() == "2026-12-21T13:30:00-06:00"
    assert c.url.startswith("https://comprasmx.buengobierno.gob.mx/")


def test_varias_partidas_y_fecha_vacia():
    cs = list(leer_csv(MUESTRA))
    assert len(cs) == 9
    assert any(x.partidas == ("27101", "27201") for x in cs)
    assert any(x.apertura is None for x in cs)


def test_titulo_cortado_se_completa_con_la_descripcion():
    c = {x.numero: x for x in leer_csv(MUESTRA)}["LA-13-KDN-013KDN001-N-399-2026"]
    assert c.titulo.endswith("S.A. DE C.V.")


def test_extraer_bien():
    r = extraer(HOY, {}, cliente({"_2026.csv": respuesta(BYTES)}))
    assert r.ok and r.leidos == {2026: 9} and len(list(r.concursos)) == 9


def test_rechaza_pagina_de_error():
    r = extraer(HOY, {}, cliente({"_2026.csv": respuesta("<html>Mantenimiento</html>")}))
    assert not r.ok and list(r.concursos) == [] and "columnas" in r.error


def test_rechaza_archivo_cortado():
    r = extraer(HOY, {2026: 12}, cliente({"_2026.csv": respuesta(BYTES)}))
    assert not r.ok and "9" in r.error and "12" in r.error


def test_tolera_una_baja_pequena():
    # 9 de 9.05 está por encima del 99%
    assert extraer(HOY, {2026: 9}, cliente({"_2026.csv": respuesta(BYTES)})).ok


def test_enero_sin_archivo_nuevo():
    c = cliente({"_2026.csv": respuesta(BYTES), "_2027.csv": NO_EXISTE})
    assert extraer(date(2027, 1, 5), {}, c).ok


def test_febrero_sin_archivo_nuevo_es_falla():
    c = cliente({"_2026.csv": respuesta(BYTES), "_2027.csv": NO_EXISTE})
    r = extraer(date(2027, 2, 1), {}, c)
    assert not r.ok and "2027" in r.error


def test_portal_caido_no_truena():
    import httpx

    r = extraer(HOY, {}, cliente({"_2026.csv": httpx.ConnectError("sin red")}))
    assert not r.ok and r.error


def test_rechaza_corte_a_media_fila():
    corte = BYTES[: BYTES.rindex(b"ADJUDICADO")]
    r = extraer(HOY, {2026: 9}, cliente({"_2026.csv": respuesta(corte)}))
    assert not r.ok and r.concursos == []


def test_primera_lectura_exige_un_minimo(monkeypatch):
    monkeypatch.setattr("radar.fuentes.comprasmx.MINIMO_INICIAL", {2026: 90_000}, raising=False)
    assert not extraer(HOY, {}, cliente({"_2026.csv": respuesta(BYTES)})).ok


def test_rechaza_cambio_de_formato_de_fecha():
    import re

    otro = re.sub(rb"(\d{4})-(\d\d)-(\d\d) (\d\d:\d\d:\d\d)", rb"\3/\2/\1 \4", BYTES)
    r = extraer(HOY, {}, cliente({"_2026.csv": respuesta(otro)}))
    assert not r.ok and "fechas" in r.error


def test_un_anio_malo_no_pierde_el_bueno():
    c = cliente({"_2026.csv": respuesta(BYTES), "_2027.csv": respuesta("caído", 503)})
    r = extraer(date(2027, 1, 5), {}, c)
    assert not r.ok and len(r.concursos) == 9 and r.leidos == {2026: 9} and "2027" in r.error


def test_enero_con_archivo_nuevo_solo_con_encabezado():
    c = cliente({"_2026.csv": respuesta(BYTES), "_2027.csv": respuesta(BYTES.split(b"\n")[0] + b"\n")})
    assert extraer(date(2027, 1, 5), {}, c).ok


def test_enero_el_archivo_nuevo_desaparece_despues_de_leerse():
    c = cliente({"_2026.csv": respuesta(BYTES), "_2027.csv": NO_EXISTE})
    assert not extraer(date(2027, 1, 20), {2027: 500}, c).ok
