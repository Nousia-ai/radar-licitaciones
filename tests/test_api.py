import os

import pytest
from fastapi.testclient import TestClient

from tests.test_corrida import portales

H = {"X-Radar-Token": "secreto"}


@pytest.fixture
def api(con, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    monkeypatch.setenv("RADAR_TOKEN", "secreto")
    from radar import api as modulo

    monkeypatch.setattr(modulo, "nuevo_cliente", portales)
    with TestClient(modulo.app) as c:
        yield c


def test_salud_sin_token(api):
    assert api.get("/salud").json() == {"ok": True}


@pytest.mark.parametrize("metodo,ruta", [("post", "/corridas"), ("post", "/alertas"), ("post", "/alertas/1/enviada"), ("put", "/concursos/1/ia")])
def test_exige_token(api, metodo, ruta):
    assert getattr(api, metodo)(ruta).status_code == 401
    assert getattr(api, metodo)(ruta, headers={"X-Radar-Token": "otro"}).status_code == 401


def test_flujo_completo(api):
    r = api.post("/corridas", headers=H).json()
    assert len(r["fuentes"]) == 3
    a = api.post("/alertas?semanal=true", headers=H).json()
    assert a["enviar"]
    assert api.post(f"/alertas/{a['alerta_id']}/enviada", headers=H).status_code == 200
    assert api.post("/alertas/999/enviada", headers=H).status_code == 404


def test_ia(api, con):
    api.post("/corridas", headers=H)
    i = con.execute("select concurso_id from evaluaciones limit 1").fetchone()[0]
    ia = {"resumen": "r", "productos": ["p"], "por_que": "q", "confirmar": ["c"]}
    assert api.put(f"/concursos/{i}/ia", headers=H, json=ia).status_code == 200
    assert api.put("/concursos/999999/ia", headers=H, json=ia).status_code == 404
    assert api.put(f"/concursos/{i}/ia", headers=H, json={"resumen": 3}).status_code == 422


def test_corrida_simultanea(api, con):
    con.execute("select pg_advisory_lock(7216)")
    assert api.post("/corridas", headers=H).status_code == 409


def test_alerta_durante_corrida(api, con):
    con.execute("select pg_advisory_lock(7216)")
    assert api.post("/alertas", headers=H).status_code == 409


def test_conteos_exige_token(api):
    assert api.get("/conteos").status_code == 401


def test_conteos_tras_corrida(api, con):
    api.post("/corridas", headers=H)
    r = api.get("/conteos", headers=H).json()
    total = sum(f["total"] for f in r["por_resultado"])
    assert total == con.execute("select count(*) from evaluaciones").fetchone()[0]
    assert {"fuente", "anio", "resultado", "total"} <= set(r["por_resultado"][0])
    fuera = con.execute("select count(*) from concursos where fuente <> 'comprasmx'").fetchone()[0]
    assert len(r["fuera_de_comprasmx"]) == min(fuera, 50)
    assert {f["fuente"] for f in r["ultimas_corridas"]} == {"comprasmx", "senado", "dof"}


def test_borrar_ia_la_vuelve_a_pedir(api, con):
    r = api.post("/corridas", headers=H).json()
    i = r["por_resumir"][0]["id"]
    ia = {"resumen": "r"}
    assert api.put(f"/concursos/{i}/ia", headers=H, json=ia).status_code == 200
    assert i not in [c["id"] for c in api.post("/corridas", headers=H).json()["por_resumir"]]
    assert api.delete(f"/concursos/{i}/ia").status_code == 401
    assert api.delete(f"/concursos/{i}/ia", headers=H).status_code == 200
    assert i in [c["id"] for c in api.post("/corridas", headers=H).json()["por_resumir"]]
    assert api.delete("/concursos/999999/ia", headers=H).status_code == 404
