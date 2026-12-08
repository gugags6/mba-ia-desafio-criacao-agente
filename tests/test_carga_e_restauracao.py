"""Schema, carga inicial a partir dos JSON e restauração."""

import hashlib
import json

from app.dominio.reservas import ReservasService
from app.dominio.sessoes import SessoesService
from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.visitantes import VisitantesService
from app.persistencia.carga_inicial import inicializar, restaurar
from app.persistencia.repositorios import catalogo, reservas as reservas_repo


def _hashes(dados_dir):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(dados_dir.iterdir())}


def test_carga_inicial_reflete_os_json(db, dados_dir):
    reservas_json = json.loads((dados_dir / "reservas.json").read_text(encoding="utf-8"))
    visitantes_json = json.loads((dados_dir / "visitantes.json").read_text(encoding="utf-8"))
    with db.conexao() as conn:
        assert len(catalogo.listar_apartamentos(conn)) == 6
        areas = {a.id: a for a in catalogo.listar_areas(conn)}
        assert areas["quadra"].taxa == 0 and not areas["quadra"].gera_cobranca
        assert areas["salao-de-festas"].gera_cobranca
        rows = conn.execute("SELECT codigo, apartamento, area, data FROM reservas WHERE status='ativa'").fetchall()
        assert sorted(tuple(r) for r in rows) == sorted(
            (r["codigo"], r["apartamento"], r["area"], r["data"]) for r in reservas_json
        )
        assert conn.execute("SELECT count(*) FROM visitantes").fetchone()[0] == len(visitantes_json)
        for r in reservas_json:
            assert reservas_repo.codigo_ja_emitido(conn, r["codigo"])
    assert [r.codigo for r in ReservasService(db).listar("101")] == ["RSV-1377"]
    assert [(v.nome, v.data) for v in VisitantesService(db).listar("302")] == [("Marina Duarte", "2030-03-16")]


def test_inicializar_nao_apaga_dados_existentes(db, dados_dir):
    ReservasService(db).criar("101", "quadra", "2030-04-06")
    assert inicializar(db, dados_dir) is False  # simula reinício da API
    assert len(ReservasService(db).listar("101")) == 2


def test_restauracao_volta_ao_estado_inicial_sem_tocar_nos_json(db, dados_dir, tmp_path):
    antes = _hashes(dados_dir)
    reservas = ReservasService(db)
    criada = reservas.criar("101", "quadra", "2030-04-06").reserva
    reservas.cancelar("101", codigo="RSV-1377")
    VisitantesService(db).autorizar("101", "Joana Ribeiro", "2030-04-21")
    SessoesService(db).vincular("s1", "101")
    ConfirmacoesService(db).registrar(id="c1", session_id="s1", acao="x", detalhes={})
    sessoes_db = tmp_path / "sessions.db"
    sessoes_db.write_bytes(b"x")

    restaurar(db, dados_dir, sessoes_db)

    assert [r.codigo for r in reservas.listar("101")] == ["RSV-1377"]
    assert [v.nome for v in VisitantesService(db).listar("101")] == []
    assert not SessoesService(db).existe("s1")
    assert ConfirmacoesService(db).pendentes("s1") == []
    assert not sessoes_db.exists()
    with db.conexao() as conn:  # o código emitido antes da restauração continua "gasto"
        assert reservas_repo.codigo_ja_emitido(conn, criada.codigo)
    assert _hashes(dados_dir) == antes
