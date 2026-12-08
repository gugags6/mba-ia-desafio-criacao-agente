"""Visitantes, vínculo sessão->apartamento e confirmações."""

import sqlite3

import pytest

from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.sessoes import SessaoInexistente, SessoesService
from app.dominio.validacao import DadoInvalido
from app.dominio.visitantes import VisitantesService


# --- Visitantes ---------------------------------------------------------------

def test_autorizar_visitante_e_listar_so_do_apartamento(db):
    servico = VisitantesService(db)
    r = servico.autorizar("101", "  Joana   Ribeiro ", "2030-04-21")
    assert r.status == "autorizado" and r.visitante.nome == "Joana Ribeiro"
    assert [(v.nome, v.data) for v in servico.listar("101")] == [("Joana Ribeiro", "2030-04-21")]
    assert "Joana Ribeiro" not in [v.nome for v in servico.listar("302")]


def test_autorizacao_repetida_nao_duplica(db):
    servico = VisitantesService(db)
    servico.autorizar("101", "Joana Ribeiro", "2030-04-21", origem="call-1")
    assert servico.autorizar("101", "Joana Ribeiro", "2030-04-21", origem="call-1").status == "autorizado"
    assert servico.autorizar("101", "joana ribeiro", "2030-04-21").status == "ja_autorizado"
    assert len(servico.listar("101")) == 1


def test_visitante_com_nome_vazio_e_recusado(db):
    with pytest.raises(DadoInvalido):
        VisitantesService(db).autorizar("101", "   ", "2030-04-21")


# --- Sessões ------------------------------------------------------------------

def test_sessao_guarda_apartamento(db):
    servico = SessoesService(db)
    servico.vincular("s1", "101")
    assert servico.apartamento_da_sessao("s1") == "101"
    with pytest.raises(SessaoInexistente):
        servico.apartamento_da_sessao("nao-existe")


def test_apartamento_da_sessao_e_imutavel(db):
    SessoesService(db).vincular("s1", "101")
    with pytest.raises(sqlite3.IntegrityError, match="imutável"):
        with db.transacao() as conn:
            conn.execute("UPDATE sessoes SET apartamento='302' WHERE session_id='s1'")
    with pytest.raises(sqlite3.IntegrityError):
        SessoesService(db).vincular("s1", "302")
    assert SessoesService(db).apartamento_da_sessao("s1") == "101"


def test_sessao_de_apartamento_inexistente_e_recusada(db):
    with pytest.raises(DadoInvalido):
        SessoesService(db).vincular("s1", "999")


# --- Confirmações -------------------------------------------------------------

@pytest.fixture
def confirmacoes(db):
    SessoesService(db).vincular("s1", "101")
    SessoesService(db).vincular("s2", "201")
    servico = ConfirmacoesService(db)
    servico.registrar(
        id="conf-1", session_id="s1", acao="reservar_area",
        detalhes={"area": "salao-de-festas", "data": "2030-04-20"}, call_id="fc-1", invocation_id="inv-1",
    )
    return servico


def test_confirmacao_registrada_aparece_como_pendente_da_sessao(confirmacoes):
    [c] = confirmacoes.pendentes("s1")
    assert (c.id, c.status, c.call_id, c.invocation_id) == ("conf-1", "pendente", "fc-1", "inv-1")
    assert c.detalhes == {"area": "salao-de-festas", "data": "2030-04-20"}
    assert confirmacoes.pendentes("s2") == []


def test_confirmacao_so_pode_ser_respondida_uma_vez(confirmacoes):
    c = confirmacoes.responder("s1", "conf-1", True)
    assert c.status == "aprovada" and c.respondida_em
    assert confirmacoes.responder("s1", "conf-1", True) is None
    assert confirmacoes.responder("s1", "conf-1", False) is None
    assert confirmacoes.pendentes("s1") == []


def test_rejeicao_tambem_e_definitiva(confirmacoes):
    assert confirmacoes.responder("s1", "conf-1", False).status == "rejeitada"
    assert confirmacoes.responder("s1", "conf-1", True) is None


def test_id_inexistente_ou_de_outra_sessao_nao_e_aceito(confirmacoes):
    assert confirmacoes.responder("s1", "id-inexistente", True) is None
    assert confirmacoes.responder("s2", "conf-1", True) is None
    assert [c.id for c in confirmacoes.pendentes("s1")] == ["conf-1"]


def test_resposta_definitiva_tambem_no_banco(db, confirmacoes):
    confirmacoes.responder("s1", "conf-1", False)
    with pytest.raises(sqlite3.IntegrityError, match="já respondida"):
        with db.transacao() as conn:
            conn.execute("UPDATE confirmacoes SET status='aprovada' WHERE id='conf-1'")
