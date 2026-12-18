import csv
import tempfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import httpx

from radar.modelos import Concurso, ResultadoFuente
from radar.normaliza import fecha_hora, sin_acentos
from radar.red import ErrorDescarga, descargar

FUENTE = "comprasmx"
URL = (
    "https://upcp-cnetservicios.buengobierno.gob.mx/norah/documentos/recursos/lck/"
    "expedientes/obtener/Expedientes_ComprasMX_{anio}.csv"
)
PRIMER_ANIO = 2026
MINIMO_INICIAL = {2026: 90_000}  # sin lectura previa; el 16-12-2026 traía 95,465
MAX_FECHAS_ILEGIBLES = 0.01
CAMPOS_FECHA = ("Fecha publicación", "Fecha apertura", "Fecha y hora junta de aclaraciones", "Fecha de fallo")
MINIMO = 0.99  # proporción aceptable contra la última lectura buena
COLUMNAS = {
    "Orden de gobierno", "Institución", "Código del expediente", "Título del expediente",
    "Tipo elemento", "Tipo Procedimiento", "Número de procedimiento/proyecto",
    "Nombre anuncio", "Descripción anuncio", "Partida específica", "Forma de participación",
    "Entidad Federativa", "Fecha publicación", "Estatus procedimiento", "Fecha apertura",
    "Fecha y hora junta de aclaraciones", "Fecha de fallo", "Dirección del anuncio",
}


class ArchivoInvalido(Exception):
    pass


def anios_a_leer(hoy: date) -> list[int]:
    return sorted({max(hoy.year - 1, PRIMER_ANIO), hoy.year})


def _titulo(nombre: str, descripcion: str) -> str:
    """El portal corta los nombres a 80 caracteres; si la descripción lo continúa, se usa."""
    if len(nombre) >= 78 and sin_acentos(descripcion).startswith(sin_acentos(nombre)):
        return descripcion
    return nombre


def leer_csv(ruta: Path) -> Iterator[Concurso]:
    with open(ruta, encoding="windows-1252", errors="replace", newline="") as f:
        filas = csv.DictReader(f)
        filas.fieldnames = [(c or "").strip() for c in filas.fieldnames or []]
        faltan = COLUMNAS - set(filas.fieldnames)
        if faltan:
            raise ArchivoInvalido(f"faltan columnas esperadas: {', '.join(sorted(faltan)[:3])}")
        con_fecha = ilegibles = 0
        for fila in filas:
            if None in fila or None in fila.values():
                raise ArchivoInvalido(f"la línea {filas.line_num} está cortada o mal formada")
            v = {k: x.strip() for k, x in fila.items()}
            for campo in CAMPOS_FECHA:
                if v[campo]:
                    con_fecha += 1
                    ilegibles += fecha_hora(v[campo]) is None
            numero, expediente = v["Número de procedimiento/proyecto"], v["Código del expediente"]
            nombre = v["Nombre anuncio"] or v["Título del expediente"]
            yield Concurso(
                fuente=FUENTE,
                clave=f"{expediente}|{numero}",
                numero=numero or expediente,
                titulo=_titulo(nombre, v["Descripción anuncio"]),
                descripcion=v["Descripción anuncio"],
                institucion=v["Institución"],
                orden_gobierno=v["Orden de gobierno"],
                estado=v["Entidad Federativa"],
                tipo_elemento=v["Tipo elemento"],
                tipo_procedimiento=v["Tipo Procedimiento"],
                partidas=tuple(p.strip() for p in v["Partida específica"].split(",") if p.strip()),
                participacion=v["Forma de participación"],
                estatus=v["Estatus procedimiento"],
                publicado=fecha_hora(v["Fecha publicación"]),
                aclaraciones=fecha_hora(v["Fecha y hora junta de aclaraciones"]),
                apertura=fecha_hora(v["Fecha apertura"]),
                fallo=fecha_hora(v["Fecha de fallo"]),
                url=v["Dirección del anuncio"],
            )
        if ilegibles > con_fecha * MAX_FECHAS_ILEGIBLES:
            raise ArchivoInvalido("cambió el formato de las fechas")


def extraer(hoy: date, previos: dict[int, int], cliente: httpx.Client) -> ResultadoFuente:
    """Cada año se valida por separado: un archivo malo no hace perder el bueno."""
    todos: list[Concurso] = []
    leidos: dict[int, int] = {}
    errores: list[str] = []
    with tempfile.TemporaryDirectory() as carpeta:
        for anio in anios_a_leer(hoy):
            # En enero el archivo del año nuevo puede no existir todavía, o venir vacío.
            estreno = anio == hoy.year and hoy.month == 1 and anio > PRIMER_ANIO and anio not in previos
            ruta = Path(carpeta) / f"{anio}.csv"
            try:
                descargar(cliente, URL.format(anio=anio), ruta)
                lote = list(leer_csv(ruta))
            except ErrorDescarga as e:
                if not (estreno and e.codigo in (400, 404)):  # el portal contesta 400 si no existe
                    errores.append(f"el archivo {anio} {e}")
                continue
            except (ArchivoInvalido, csv.Error) as e:
                errores.append(f"el archivo {anio} no es válido: {e}")
                continue
            finally:
                ruta.unlink(missing_ok=True)
            if not lote and estreno:
                continue
            esperado = previos[anio] * MINIMO if anio in previos else MINIMO_INICIAL.get(anio, 1)
            if len(lote) < esperado:
                errores.append(f"el archivo {anio} llegó incompleto: {len(lote)} registros contra {previos.get(anio) or esperado} esperados")
                continue
            leidos[anio] = len(lote)
            todos += lote
    return ResultadoFuente(FUENTE, not errores, todos, leidos, "; ".join(errores) or None)
