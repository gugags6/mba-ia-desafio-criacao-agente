"""Garantia 1: cobrança ou acesso só com confirmação aprovada no sistema."""

import inspect

import pytest

from app.dominio.confirmacao import autorizacao_exige_confirmacao, reserva_exige_confirmacao
from app.dominio.operacoes import OperacoesMorador
from app.persistencia.modelos import Area
from tests.conftest import contar_reservas

SALAO, DATA = "salao-de-festas", "2030-04-20"


def _pedir(ops, confirmacoes, ctx, call_id, conf_id, area=SALAO, data=DATA):
    """Simula a tool + API: chama o caso de uso e registra a pendência que ele pediu."""
    r = ops.solicitar_reserva(ctx, area, data, call_id=call_id)
    assert r["status"] == "requer_confirmacao"
    confirmacoes.registrar(id=conf_id, session_id=ctx.session_id, acao=r["acao"], detalhes=r["detalhes"], call_id=call_id)
    return r


# --- Unitários: política ---------------------------------------------------------

def test_politica_de_confirmacao():
    assert reserva_exige_confirmacao(Area("salao-de-festas", "Salão", 150.0))
    assert reserva_exige_confirmacao(Area("churrasqueira", "Churrasqueira", 80.0))
    assert not reserva_exige_confirmacao(Area("quadra", "Quadra", 0.0))
    assert autorizacao_exige_confirmacao()


def test_sinal_de_confirmacao_so_vem_do_runtime():
    """O único parâmetro de confirmação é keyword-only e vem do ToolContext (Runner),
    nunca de argumento de tool (test_tools confere que as declarações não o expõem)."""
    for metodo in (OperacoesMorador.solicitar_reserva, OperacoesMorador.solicitar_autorizacao_visitante):
        params = inspect.signature(metodo).parameters
        confirmacao = [n for n in params if "confirm" in n or "aprov" in n]
        assert confirmacao == ["confirmacao_runtime"]
        assert params["confirmacao_runtime"].kind is inspect.Parameter.KEYWORD_ONLY
        assert params["confirmacao_runtime"].default is None


# --- Integração: reserva com taxa ------------------------------------------------

def test_reserva_com_taxa_fica_pendente_e_nada_e_gravado(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    r = _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    assert r["detalhes"] == {"area": SALAO, "area_nome": "Salão de festas", "data": DATA, "taxa": 150.0}
    assert contar_reservas(db, SALAO, DATA) == 0
    assert [c.id for c in confirmacoes.pendentes("s1")] == ["conf-1"]
    # Reexecução enquanto pendente (ex.: retomada at-least-once) continua sem gravar.
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1")["status"] == "aguardando_confirmacao"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_negar_nao_altera_nada_e_nao_pode_ser_reaproveitado(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    assert confirmacoes.responder("s1", "conf-1", False).status == "rejeitada"
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1")["status"] == "rejeitada"
    assert contar_reservas(db, SALAO, DATA) == 0
    assert confirmacoes.responder("s1", "conf-1", True) is None  # já respondida
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1")["status"] == "rejeitada"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_aprovar_executa_uma_unica_vez(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    assert confirmacoes.responder("s1", "conf-1", True).status == "aprovada"
    primeira = ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1", confirmacao_runtime=True)
    assert primeira["status"] == "reservada" and primeira["gera_cobranca"] is True
    # Retomada repetida da mesma chamada: idempotente, mesma reserva.
    segunda = ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1", confirmacao_runtime=True)
    assert segunda["reserva"]["codigo"] == primeira["reserva"]["codigo"]
    assert confirmacoes.responder("s1", "conf-1", True) is None  # reenvio -> 409
    assert contar_reservas(db, SALAO, DATA, "101") == 1


def test_negar_e_depois_pedir_de_novo_e_aprovar(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    confirmacoes.responder("s1", "conf-1", False)
    _pedir(ops, confirmacoes, ctx, "fc-2", "conf-2")
    confirmacoes.responder("s1", "conf-2", True)
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-2", confirmacao_runtime=True)["status"] == "reservada"
    assert contar_reservas(db, SALAO, DATA, "101") == 1


def test_confirmacao_de_outra_sessao_nao_autoriza(db, ops, confirmacoes, sessao):
    s1, s2 = sessao("s1", "101"), sessao("s2", "101")
    _pedir(ops, confirmacoes, s2, "fc-1", "conf-1")
    confirmacoes.responder("s2", "conf-1", True)
    assert confirmacoes.responder("s1", "conf-1", True) is None
    # Mesma call_id, mas na sessão s1: não há aprovação nesta sessão.
    assert ops.solicitar_reserva(s1, SALAO, DATA, call_id="fc-1")["status"] == "requer_confirmacao"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_aprovacao_nao_vale_para_outros_argumentos(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    confirmacoes.responder("s1", "conf-1", True)
    assert ops.solicitar_reserva(ctx, SALAO, "2030-04-27", call_id="fc-1", confirmacao_runtime=True)["status"] == "rejeitada"
    assert ops.solicitar_reserva(ctx, "churrasqueira", DATA, call_id="fc-1", confirmacao_runtime=True)["status"] == "rejeitada"
    assert contar_reservas(db, SALAO, "2030-04-27") == 0 and contar_reservas(db, "churrasqueira", DATA) == 0


def test_sem_call_id_acao_confirmavel_nunca_executa(db, ops, sessao):
    ctx = sessao("s1", "101")
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id=None)["status"] == "requer_confirmacao"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_area_sem_taxa_nao_pede_confirmacao(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    r = ops.solicitar_reserva(ctx, "quadra", "2030-04-06", call_id="fc-q")
    assert r["status"] == "reservada" and r["gera_cobranca"] is False
    assert confirmacoes.pendentes("s1") == []
    assert contar_reservas(db, "quadra", "2030-04-06", "101") == 1


def test_data_ocupada_nao_gera_confirmacao(ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    assert ops.solicitar_reserva(ctx, SALAO, "2030-03-16", call_id="fc-1")["status"] == "indisponivel"


# --- Portão de execução: banco + runtime -------------------------------------------

def test_aprovado_no_banco_sem_retomada_do_runner_nao_executa(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    confirmacoes.responder("s1", "conf-1", True)
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1")["status"] == "aguardando_confirmacao"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_runtime_confirmado_sem_aprovacao_no_banco_nao_executa(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")  # pendente no banco
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1", confirmacao_runtime=True)["status"] == "aguardando_confirmacao"
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-novo", confirmacao_runtime=True)["status"] == "requer_confirmacao"
    assert contar_reservas(db, SALAO, DATA) == 0


def test_runtime_negado_prevalece(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    _pedir(ops, confirmacoes, ctx, "fc-1", "conf-1")
    confirmacoes.responder("s1", "conf-1", True)
    assert ops.solicitar_reserva(ctx, SALAO, DATA, call_id="fc-1", confirmacao_runtime=False)["status"] == "rejeitada"
    assert contar_reservas(db, SALAO, DATA) == 0


# --- Integração: visitante -------------------------------------------------------

def test_visitante_sempre_exige_confirmacao_e_grava_uma_vez(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    r = ops.solicitar_autorizacao_visitante(ctx, "Joana Ribeiro", "2030-04-21", call_id="fc-v")
    assert r["status"] == "requer_confirmacao"
    assert r["detalhes"] == {"nome": "Joana Ribeiro", "data": "2030-04-21"}
    assert ops.meus_visitantes(ctx)["visitantes"] == []
    confirmacoes.registrar(id="conf-v", session_id="s1", acao=r["acao"], detalhes=r["detalhes"], call_id="fc-v")
    confirmacoes.responder("s1", "conf-v", True)
    for _ in range(2):  # retomada repetida: idempotente
        r = ops.solicitar_autorizacao_visitante(ctx, "Joana Ribeiro", "2030-04-21", call_id="fc-v", confirmacao_runtime=True)
        assert r["status"] == "autorizado"
    assert ops.meus_visitantes(ctx)["visitantes"] == [{"nome": "Joana Ribeiro", "data": "2030-04-21"}]


def test_visitante_negado_nao_e_gravado(ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    r = ops.solicitar_autorizacao_visitante(ctx, "Joana Ribeiro", "2030-04-21", call_id="fc-v")
    confirmacoes.registrar(id="conf-v", session_id="s1", acao=r["acao"], detalhes=r["detalhes"], call_id="fc-v")
    confirmacoes.responder("s1", "conf-v", False)
    assert ops.solicitar_autorizacao_visitante(ctx, "Joana Ribeiro", "2030-04-21", call_id="fc-v")["status"] == "rejeitada"
    assert ops.meus_visitantes(ctx)["visitantes"] == []


@pytest.mark.parametrize("nome,data", [("", "2030-04-21"), ("Joana", "21/04/2030")])
def test_entrada_invalida_vira_resultado_e_nao_excecao(ops, sessao, nome, data):
    ctx = sessao("s1", "101")
    assert ops.solicitar_autorizacao_visitante(ctx, nome, data, call_id="x")["status"] == "dado_invalido"
