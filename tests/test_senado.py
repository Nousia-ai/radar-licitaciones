from datetime import date

from radar.fuentes import senado
from tests.conftest import DATOS, cliente, respuesta

HOY = date(2026, 12, 17)
VACIO = (DATOS / "senado_vacio.html").read_text()


def leer(html):
    return senado.extraer(cliente({"licitacion": respuesta(html)}), HOY)


def test_vacio():
    r = leer(VACIO)
    assert r.ok and r.concursos == []


def test_con_licitacion():
    html = "<main><h1>Licitaciones</h1><div>SEN/DGRMSG/L030/2027 Suministro de uniformes <a href='/b.pdf'>Bases</a></div></main>"
    (c,) = leer(html).concursos
    assert c.clave == "SEN/DGRMSG/L030/2027" and "uniformes" in c.titulo and c.fuente == "senado"
    assert c.publicado.date() == HOY


def test_formato_desconocido_avisa():
    r = leer("<main>Nueva página</main>")
    assert not r.ok and "cambió" in r.error


def test_caido():
    assert not senado.extraer(cliente({}), HOY).ok
