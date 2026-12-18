from importlib.resources import files

import psycopg


def conectar(url: str) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=True)


def crear_esquema(con: psycopg.Connection) -> None:
    con.execute("set timezone to 'America/Mexico_City'")
    con.execute(files("radar").joinpath("schema.sql").read_text(encoding="utf-8"))
