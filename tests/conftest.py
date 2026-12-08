"""Fixtures: um banco SQLite novo por teste, carregado a partir de dados/ (somente leitura)."""

from pathlib import Path

import pytest

from app import config
from app.persistencia.carga_inicial import inicializar
from app.persistencia.db import Database


@pytest.fixture
def dados_dir() -> Path:
    return config.DADOS_DIR


@pytest.fixture
def db(tmp_path: Path, dados_dir: Path) -> Database:
    banco = Database(tmp_path / "aurora.db")
    inicializar(banco, dados_dir)
    return banco


# --- Fixtures das garantias ----------------------------------------------------

from app.dominio.confirmacoes import ConfirmacoesService  # noqa: E402
from app.dominio.contexto import ContextoMorador, resolver_contexto  # noqa: E402
from app.dominio.operacoes import OperacoesMorador  # noqa: E402
from app.dominio.sessoes import SessoesService  # noqa: E402


@pytest.fixture
def ops(db) -> OperacoesMorador:
    return OperacoesMorador(db)


@pytest.fixture
def confirmacoes(db) -> ConfirmacoesService:
    return ConfirmacoesService(db)


@pytest.fixture
def sessao(db):
    """Fábrica: cria a sessão `session_id` do `apartamento` e devolve o contexto resolvido."""
    sessoes = SessoesService(db)

    def criar(session_id: str, apartamento: str) -> ContextoMorador:
        sessoes.vincular(session_id, apartamento)
        return resolver_contexto(sessoes, session_id)

    return criar


def contar_reservas(db, area: str, data: str, apartamento: str | None = None) -> int:
    sql = "SELECT count(*) FROM reservas WHERE area=? AND data=? AND status='ativa'"
    params = [area, data]
    if apartamento:
        sql += " AND apartamento=?"
        params.append(apartamento)
    with db.conexao() as conn:
        return conn.execute(sql, params).fetchone()[0]
