"""Convocatorias del Senado publicadas en el Diario Oficial de la Federación."""
import re
from datetime import date, datetime, timedelta

import httpx
from bs4 import BeautifulSoup

from radar.config import TZ
from radar.modelos import Concurso, ResultadoFuente
from radar.normaliza import sin_acentos
from radar.red import ErrorDescarga, obtener

FUENTE = "dof"
LISTA = "https://sidof.segob.gob.mx/dof/sidof/notas/{:%d-%m-%Y}"
NOTA = "https://sidof.segob.gob.mx/notas/docFuente/{}"
NUMERO = re.compile(r"SEN/DGRMSG/L\d+/\d{4}")
MESES = {m: i for i, m in enumerate(
    "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE".split(), 1)}
FECHA = re.compile(r"(\d{1,2}) DE (" + "|".join(MESES) + r")(?: DEL?)? (\d{4})")
HORA = re.compile(r"(\d{1,2})(?:[:.](\d{2}))?\s*(?:HORAS|HRS|H\b)|(\d{1,2}):(\d{2})")
SIN_HORA = (23, 59)  # marca interna: se conoce el día pero no la hora
COLUMNAS = {"aclaraciones": "JUNTA", "apertura": "RECEP", "fallo": "FALLO"}
PARRAFO = "\x1e"


def notas_senado(lista: dict) -> list[int]:
    notas = [n for k in ("NotasMatutinas", "NotasVespertinas", "NotasExtraordinarias") for n in lista.get(k) or []]
    return [n["codNota"] for n in notas if sin_acentos(n.get("titulo") or "").startswith("CAMARA DE SENADORES")]


def _limpio(texto: str) -> str:
    return " ".join(texto.replace("\xa0", " ").split())


def _fecha(texto: str) -> date | None:
    if not (m := FECHA.search(sin_acentos(texto))):
        return None
    try:
        return date(int(m[3]), MESES[m[2]], int(m[1]))
    except ValueError:
        return None


def _fecha_hora(texto: str) -> datetime | None:
    dia, hora = _fecha(texto), HORA.search(sin_acentos(texto))
    if not dia:
        return None
    h, m = (int(hora[1] or hora[3]), int(hora[2] or hora[4] or 0)) if hora else SIN_HORA
    return datetime(dia.year, dia.month, dia.day, h, m, tzinfo=TZ) if h < 24 and m < 60 else None


def _leer_tabla(tabla) -> tuple[dict, str]:
    filas = [[_limpio(c.get_text("")) for c in f.find_all("td")] for f in tabla.find_all("tr")]
    fechas, notas = {}, []
    encabezado = [sin_acentos(c) for c in filas[0]] if filas else []
    if any(c.startswith("JUNTA") for c in encabezado):
        for campo, inicio in COLUMNAS.items():
            i = next((i for i, c in enumerate(encabezado) if c.startswith(inicio)), None)
            if i is not None and len(filas) > 1 and i < len(filas[1]):
                fechas[campo] = _fecha_hora(filas[1][i])
        filas = filas[2:]
    notas = [" ".join(f) for f in filas if any(f)]
    return fechas, " ".join(notas)


def leer_nota(html: str, cod_nota: int, publicado: date) -> list[Concurso]:
    """Licitaciones de la nota que traen calendario."""
    sopa = BeautifulSoup(html, "html.parser")
    for p in sopa.find_all(["p", "br"]):
        p.insert_before("\n" if p.find_parent("table") else PARRAFO)
    tablas = []
    for t in sopa.find_all("table"):
        tablas.append(_leer_tabla(t))
        t.replace_with(f"{PARRAFO}@@{len(tablas) - 1}@@{PARRAFO}")
    texto = sopa.get_text("")
    limite = re.search(r"adquirir bases:(.{0,80})", _limpio(texto), re.I)
    inicios = []
    for m in NUMERO.finditer(texto):
        if m[0] not in [i[0] for i in inicios]:
            inicios.append((m[0], m.end()))
    salida = []
    for k, (numero, fin) in enumerate(inicios):
        tramo = texto[fin: inicios[k + 1][1] - len(inicios[k + 1][0]) if k + 1 < len(inicios) else None]
        titulo = _limpio(tramo.split(PARRAFO)[0])
        titulo = re.sub(r"^[:,.\s]*(?:para (?:la|el|los|las)\s+)?", "", titulo)
        fechas, partes = {}, []
        for i in re.findall(r"@@(\d+)@@", tramo):
            f, nota = tablas[int(i)]
            fechas = fechas or f
            partes.append(nota)
        if not fechas:
            continue  # sin calendario no es una convocatoria: puede ser un fallo, una cancelación o un aviso
        salida.append(Concurso(
            fuente="senado", clave=numero, numero=numero, titulo=titulo or numero,
            descripcion=_limpio(" ".join(partes))[:4000], institucion="SENADO DE LA REPÚBLICA",
            estado="CIUDAD DE MÉXICO", tipo_procedimiento="LICITACIÓN PÚBLICA", estatus="VIGENTE",
            publicado=datetime(publicado.year, publicado.month, publicado.day, tzinfo=TZ),
            limite_bases=_fecha(limite[1]) if limite else None,
            url=NOTA.format(cod_nota), **fechas,
        ))
    return salida


def _notas_del_dia(cliente: httpx.Client, dia: date) -> list[int]:
    lista = obtener(cliente, LISTA.format(dia)).json()
    if not isinstance(lista, dict) or lista.get("messageCode") != 200 or "NotasMatutinas" not in lista:
        if dia.weekday() >= 5:
            return []  # en fin de semana no suele haber edición
        raise ErrorDescarga("contestó con un error")
    return notas_senado(lista)


def extraer(desde: date, hasta: date, cliente: httpx.Client) -> ResultadoFuente:
    concursos: list[Concurso] = []
    raras: dict[str, None] = {}
    errores: dict[str, list[str]] = {}
    dia = desde
    while dia <= hasta:
        try:
            for cod in _notas_del_dia(cliente, dia):
                html = obtener(cliente, NOTA.format(cod)).text
                encontrados = leer_nota(html, cod, dia)
                concursos += encontrados
                if not encontrados or len(encontrados) < len(set(NUMERO.findall(html))):
                    raras[NOTA.format(cod)] = None
        except (ErrorDescarga, ValueError) as e:
            motivo = str(e) if isinstance(e, ErrorDescarga) else "contestó algo ilegible"
            errores.setdefault(motivo, []).append(f"{dia:%d/%m/%Y}")
        dia += timedelta(days=1)
    error = "; ".join(f"{motivo} en {', '.join(dias)}" for motivo, dias in errores.items()) or None
    avisos = [f"El Senado publicó algo en el Diario Oficial que no pude interpretar (puede ser un fallo, una cancelación o un cambio): {u}" for u in raras]
    return ResultadoFuente(FUENTE, not error, concursos, {0: len(concursos)}, error, avisos)
