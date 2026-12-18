from datetime import date, datetime, timedelta
from html import escape

from psycopg import Connection
from psycopg.types.json import Jsonb

from radar.config import TZ
from radar.corrida import abiertos, bloqueo
from radar.filtro import ABIERTOS, cargar_criterios
from radar.fuentes.dof import SIN_HORA

MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
NOMBRES = {"comprasmx": "ComprasMX", "senado": "la página del Senado", "dof": "el Diario Oficial"}
CAMPOS = {"apertura": "Apertura", "aclaraciones": "Junta de aclaraciones", "limite_bases": "Límite para comprar bases", "estatus": "Estatus"}
SIN_DATO = "confirmar en bases"
DETENIDOS = ["CANCELADO", "SUSPENDIDO", "DESIERTO"]
NADA = {"enviar": False, "alerta_id": None, "asunto": "", "html": ""}


def _dia(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]}"


def _momento(v: datetime | None, ahora: datetime) -> str:
    if v is None:
        return SIN_DATO
    local = v.astimezone(TZ)
    hora = f"{local:%H:%M}" if (local.hour, local.minute) != SIN_HORA else f"hora por {SIN_DATO}"
    return f"{_dia(local)}, {hora}" + (" (ya pasó)" if v < ahora else "")


def _cierre(f: dict) -> date | None:
    fechas = [x for x in (f["limite_bases"], f["apertura"].astimezone(TZ).date() if f["apertura"] else None) if x]
    return min(fechas) if fechas else None


def _texto_cambio(valor: str | None) -> str:
    """Los cambios se guardan como 'AAAA-MM-DD HH:MM', 'AAAA-MM-DD' o texto."""
    if not valor:
        return "sin fecha"
    for formato in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(valor, formato)
            return _dia(d) + (f", {d:%H:%M}" if " " in valor and (d.hour, d.minute) != SIN_HORA else "")
        except ValueError:
            pass
    return valor


def _fallas_vigentes(con: Connection, avisos: list[str], ahora: datetime) -> list[tuple[str, str]]:
    """Lo que hoy impide confiar en el radar, como (clave, texto)."""
    ultimas = con.execute(
        "select distinct on (fuente) fuente, ok, error, inicio from corridas order by fuente, inicio desc, id desc").fetchall()
    vigentes = [(f, f"No pude revisar {NOMBRES.get(f, f)}: {error}") for f, ok, error, _ in ultimas if not ok]
    if ultimas and max(u[3] for u in ultimas) < ahora - timedelta(hours=25):
        vigentes.append(("atraso", "Hace más de un día que no se revisan los portales."))
    return vigentes + [(a, a) for a in avisos]


def _sin_avisar(con: Connection, vigentes: list, ahora: datetime) -> list[tuple[str, str]]:
    """Las fallas se repiten a diario mientras sigan; las publicaciones raras se avisan una sola vez."""
    enviadas = con.execute("select fallas, enviada > %s from alertas where enviada is not null", (ahora - timedelta(hours=23),)).fetchall()
    recientes = {x for fs, reciente in enviadas if reciente for x in fs}
    alguna_vez = {x for fs, _ in enviadas for x in fs}
    raras = {x: None for (xs,) in con.execute("select avisos from corridas order by id") for x in xs}
    return [(k, t) for k, t in vigentes if k not in recientes] + [(x, x) for x in raras if x not in alguna_vez]


def _cambios(con: Connection) -> dict[int, dict]:
    """Cambios ocurridos después de la última alerta enviada que incluyó a cada concurso."""
    salida: dict[int, dict] = {}
    for i, titulo, url, campo, antes, despues in con.execute(
        "with avisados as (select ac.concurso_id id, max(a.preparada) ultima from alerta_concursos ac "
        "join alertas a on a.id = ac.alerta_id where a.enviada is not null group by 1) "
        "select c.id, c.titulo, c.url, h.campo, h.antes, h.despues from avisados v "
        "join concursos c on c.id = v.id join cambios h on h.concurso_id = v.id and h.detectado > v.ultima "
        "where h.campo in ('apertura', 'aclaraciones', 'limite_bases') "
        "or (h.campo = 'estatus' and (h.despues = any(%s) or (h.antes = any(%s) and h.despues = any(%s)))) order by c.id, h.id",
        (DETENIDOS, DETENIDOS, list(ABIERTOS)),
    ):
        salida.setdefault(i, {"titulo": titulo, "url": url, "cambios": []})["cambios"].append((campo, antes, despues))
    return salida


def _enlace(url: str) -> str:
    return f'<a href="{escape(url, quote=True)}">Ver expediente</a>' if url.startswith("https://") else ""


def _ficha(f: dict, ahora: datetime) -> str:
    ia = f["ia"] or {}
    datos = [("Institución", f["institucion"]), ("Estado", f["estado"])]
    if f["limite_bases"]:
        datos.append(("Límite para comprar bases", _dia(f["limite_bases"])))
    datos += [("Aclaraciones", _momento(f["aclaraciones"], ahora)), ("Apertura", _momento(f["apertura"], ahora)),
              ("Participación", (f["participacion"] or SIN_DATO).lower())]
    if ia.get("productos"):
        datos.append(("Productos", ", ".join(ia["productos"])))
    datos.append(("Por qué aparece", f["motivo"]))
    if ia.get("por_que"):
        datos.append(("Por qué puede interesar", ia["por_que"]))
    datos.append(("Confirmar en bases", ", ".join(ia.get("confirmar") or ["cantidades", "lugar de entrega", "requisitos"])))
    filas = "".join(f"<li><b>{k}:</b> {escape(v or SIN_DATO)}</li>" for k, v in datos)
    resumen = f"<p>{escape(ia['resumen'])}</p>" if ia.get("resumen") else ""
    return (f'<div style="border-left:4px solid #2f6f4f;padding:4px 14px;margin:18px 0"><h3 style="margin:0">{escape(f["titulo"])}</h3>'
            f'<p style="margin:4px 0;color:#555">{escape(f["numero"])}</p>{resumen}<ul>{filas}</ul>{_enlace(f["url"])}</div>')


def _asunto(semanal: bool, lista: list, cambios: dict, fallas: list) -> str:
    n, m = len(lista), len(cambios)
    caidas = " ni ".join(NOMBRES[k] for k, _ in fallas if k in NOMBRES)
    nota = f" (falta revisar {caidas})" if caidas else ""
    if semanal:
        if not n:
            return "Resumen semanal: no hay licitaciones abiertas" + nota
        return f"Resumen semanal: {'1 licitación abierta' if n == 1 else f'{n} licitaciones abiertas'} para SOECIC" + nota
    if n:
        cierres = [c for c in map(_cierre, lista) if c]
        if n == 1:
            return "1 licitación nueva para SOECIC" + (f", cierra el {_dia(cierres[0])}" if cierres else "") + nota
        return f"{n} licitaciones nuevas para SOECIC" + (f", la primera cierra el {_dia(min(cierres))}" if cierres else "") + nota
    if cambios:
        return ("Cambió 1 licitación que ya te había avisado" if m == 1 else f"Cambiaron {m} licitaciones que ya te había avisado") + nota
    if caidas:
        return f"El radar no pudo revisar {caidas}"
    return "El radar de licitaciones necesita tu atención"


def preparar(con: Connection, ahora: datetime, semanal: bool) -> dict:
    with bloqueo(con):
        return _preparar(con, ahora, semanal)


def _preparar(con: Connection, ahora: datetime, semanal: bool) -> dict:
    criterios, avisos = cargar_criterios(con)
    vigentes = _fallas_vigentes(con, avisos, ahora)
    fallas, cambios, lista = _sin_avisar(con, vigentes, ahora), _cambios(con), abiertos(con, ahora)
    if not semanal:
        ya = {i for (i,) in con.execute(
            "select concurso_id from alerta_concursos ac join alertas a on a.id = ac.alerta_id where a.enviada is not null")}
        minimo = ahora + timedelta(days=criterios.dias_minimos)
        lista = [f for f in lista if f["id"] not in ya and (f["apertura"] is None or f["apertura"] >= minimo)]
        if not (lista or cambios or fallas):
            return dict(NADA)
    partes = []
    if fallas:
        partes.append('<div style="background:#fdecea;padding:10px 14px"><b>Atención</b><ul>'
                      + "".join(f"<li>{escape(t)}</li>" for _, t in fallas) + "</ul></div>")
    for resultado, encabezado in (("COINCIDE", "Coinciden con los criterios"), ("REVISAR", "Por revisar")):
        if grupo := [f for f in lista if f["resultado"] == resultado]:
            partes.append(f"<h2>{encabezado}</h2>" + "".join(_ficha(f, ahora) for f in grupo))
    if cambios:
        partes.append("<h2>Cambios en licitaciones ya avisadas</h2>" + "".join(
            f"<p><b>{escape(c['titulo'])}</b><br>" + "<br>".join(
                f"{CAMPOS[campo]}: {escape(_texto_cambio(a))} → {escape(_texto_cambio(d))}" for campo, a, d in c["cambios"])
            + f"<br>{_enlace(c['url'])}</p>" for c in cambios.values()))
    if semanal and not lista:
        partes.append("<p>No hay concursos abiertos esta semana que cumplan los criterios."
                      + (" El radar sigue funcionando." if not vigentes else "") + "</p>")
    asunto = _asunto(semanal, lista, cambios, fallas)
    html = f'<div style="font-family:Arial,sans-serif;max-width:680px;color:#222">{"".join(partes)}</div>'
    motivos = {i: "cambio" for i in cambios} | {f["id"]: "semanal" if semanal else "nuevo" for f in lista}
    with con.transaction():
        alerta = con.execute(
            "insert into alertas (tipo, asunto, html, fallas, preparada) values (%s, %s, %s, %s, %s) returning id",
            ("semanal" if semanal else "diaria", asunto, html, [k for k, _ in fallas], ahora),
        ).fetchone()[0]
        for i, motivo in motivos.items():
            con.execute("insert into alerta_concursos values (%s, %s, %s)", (alerta, i, motivo))
    return {"enviar": True, "alerta_id": alerta, "asunto": asunto, "html": html}


def confirmar_envio(con: Connection, alerta_id: int, ahora: datetime) -> None:
    if con.execute("update alertas set enviada = coalesce(enviada, %s) where id = %s", (ahora, alerta_id)).rowcount == 0:
        raise LookupError(f"No existe la alerta {alerta_id}")


def guardar_ia(con: Connection, concurso_id: int, ia: dict) -> None:
    if con.execute("update evaluaciones set ia = %s where concurso_id = %s", (Jsonb(ia), concurso_id)).rowcount == 0:
        raise LookupError(f"No existe el concurso {concurso_id}")
