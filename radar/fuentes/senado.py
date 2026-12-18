"""Página «Difusión de Licitaciones Públicas» del Senado."""
import re
from datetime import date, datetime

import httpx
from bs4 import BeautifulSoup

from radar.config import TZ
from radar.fuentes.dof import NUMERO, _limpio
from radar.modelos import Concurso, ResultadoFuente
from radar.normaliza import sin_acentos
from radar.red import ErrorDescarga, obtener

FUENTE = "senado"
URL = "https://informacionadministrativa.senado.gob.mx/licitacion"


def extraer(cliente: httpx.Client, hoy: date) -> ResultadoFuente:
    try:
        html = obtener(cliente, URL).text
    except ErrorDescarga as e:
        return ResultadoFuente(FUENTE, False, error=f"la página del Senado {e}")
    sopa = BeautifulSoup(html, "html.parser")
    concursos = {}
    for nodo in sopa.find_all(string=NUMERO):
        numero = NUMERO.search(nodo)[0]
        caja = nodo.parent
        while caja.parent is not None and len(_limpio(caja.get_text(" "))) < len(numero) + 15:
            caja = caja.parent
        titulo = re.sub(r"^[:,.\s-]+", "", _limpio(caja.get_text(" ")).replace(numero, ""))[:400]
        concursos.setdefault(numero, Concurso(
            fuente="senado", clave=numero, numero=numero, titulo=titulo or numero,
            institucion="SENADO DE LA REPÚBLICA", estado="CIUDAD DE MÉXICO",
            tipo_procedimiento="LICITACIÓN PÚBLICA", estatus="VIGENTE",
            publicado=datetime(hoy.year, hoy.month, hoy.day, tzinfo=TZ), url=URL,
        ))
    if not concursos and "NO HAY LICITACIONES VIGENTES" not in sin_acentos(sopa.get_text(" ")):
        return ResultadoFuente(FUENTE, False, error=f"la página del Senado cambió de formato; revísala a mano: {URL}")
    return ResultadoFuente(FUENTE, True, list(concursos.values()), {0: len(concursos)})
