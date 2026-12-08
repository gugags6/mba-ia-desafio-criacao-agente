"""Testes individuais das tools (chamando as funções com um ToolContext falso)."""

import json
import re

import pytest

from app.assistente.servicos import Servicos
from app.assistente.sessoes import CHAVE_APARTAMENTO
from app.assistente.tools.regulamento import criar_tools_regulamento
from app.assistente.tools.reservas import criar_tools_reservas
from app.assistente.tools.visitantes import criar_tools_visitantes
from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.sessoes import SessoesService
from google.adk.tools.tool_confirmation import ToolConfirmation

from tests.apoio import ToolContextFalso
from tests.conftest import contar_reservas


@pytest.fixture
def servicos(db):
    sessoes = SessoesService(db)
    sessoes.vincular("s1", "101")
    sessoes.vincular("s2", "201")
    return Servicos.de_banco(db)


@pytest.fixture
def tools(servicos):
    todas = criar_tools_reservas(servicos) + criar_tools_visitantes(servicos) + criar_tools_regulamento(servicos)
    return {t.name: t for t in todas}


@pytest.fixture
def f(tools):
    """Acesso às funções Python das tools pelo nome."""
    return {nome: t.func for nome, t in tools.items()}


def ctx(session_id="s1", apartamento="101", call_id="fc-1", retomada=None):
    """`retomada`: None (chamada normal) ou True/False (ToolConfirmation entregue pelo Runner)."""
    tc = ToolContextFalso(session_id, {CHAVE_APARTAMENTO: apartamento}, call_id)
    if retomada is not None:
        tc.tool_confirmation = ToolConfirmation(confirmed=retomada)
    return tc


def _sem_302(resultado):
    texto = json.dumps(resultado, ensure_ascii=False)
    assert "RSV-4821" not in texto and "Marina Duarte" not in texto
    assert not re.search(r"(?<!\d)302(?!\d)", texto)


def _aprovar(db, session_id, tc, aprovado=True, conf_id="conf-1"):
    """O que a API fará: registrar a pendência pedida pela tool e responder pela rota."""
    payload = tc.confirmacoes_pedidas[-1]["payload"]
    servico = ConfirmacoesService(db)
    servico.registrar(id=conf_id, session_id=session_id, acao=payload["acao"],
                      detalhes=payload["detalhes"], call_id=tc.function_call_id)
    assert servico.responder(session_id, conf_id, aprovado) is not None


# --- Declarações vistas pelo modelo -------------------------------------------------

def test_nomes_das_tools(tools):
    assert set(tools) == {
        "listar_minhas_reservas", "verificar_disponibilidade", "solicitar_reserva", "cancelar_reserva",
        "listar_meus_visitantes", "solicitar_autorizacao_visitante", "consultar_regulamento",
    }


def test_nenhuma_tool_expoe_apartamento_nem_contexto_ao_modelo(tools):
    for nome, tool in tools.items():
        schema = tool._get_declaration().model_dump(exclude_none=True).get("parameters_json_schema", {})
        props = set(schema.get("properties", {}))
        assert not {p for p in props if "apart" in p or "context" in p or "sess" in p}, nome
        assert not {p for p in props if "confirm" in p or "aprov" in p}, nome


# --- Contexto da sessão -------------------------------------------------------------

@pytest.mark.parametrize("nome,args", [
    ("listar_minhas_reservas", {}),
    ("solicitar_reserva", {"area": "quadra", "data": "2030-04-06"}),
    ("cancelar_reserva", {"codigo": "RSV-1377"}),
    ("listar_meus_visitantes", {}),
])
@pytest.mark.parametrize("tc", [
    ToolContextFalso("sessao-desconhecida", {CHAVE_APARTAMENTO: "101"}),
    ToolContextFalso("s1", {CHAVE_APARTAMENTO: "302"}),  # state adulterado
])
async def test_sessao_invalida_nao_executa_nada(db, f, nome, args, tc):
    r = await f[nome](tool_context=tc, **args)
    assert r["status"] == "sessao_invalida"
    assert contar_reservas(db, "quadra", "2030-03-09", "101") == 1
    assert contar_reservas(db, "quadra", "2030-04-06") == 0


# --- Reservas -----------------------------------------------------------------------

async def test_listar_minhas_reservas(f):
    r = await f["listar_minhas_reservas"](tool_context=ctx())
    assert r == {"reservas": [{"codigo": "RSV-1377", "area": "quadra", "area_nome": "Quadra poliesportiva", "data": "2030-03-09"}]}
    _sem_302(r)
    assert (await f["listar_minhas_reservas"](tool_context=ctx("s2", "201")))["reservas"][0]["codigo"] == "RSV-2950"


async def test_verificar_disponibilidade_so_livre_ou_ocupado(f):
    ocupado = await f["verificar_disponibilidade"](area="Salão de festas", data="2030-03-16", tool_context=ctx())
    assert ocupado == {"area": "salao-de-festas", "data": "2030-03-16", "disponivel": False}
    _sem_302(ocupado)
    livre = await f["verificar_disponibilidade"](area="salao-de-festas", data="2030-04-20", tool_context=ctx())
    assert livre["disponivel"] is True
    assert (await f["verificar_disponibilidade"](area="piscina", data="2030-04-20", tool_context=ctx()))["status"] == "dado_invalido"


async def test_solicitar_reserva_sem_taxa_grava_sem_confirmacao(db, f):
    tc = ctx()
    r = await f["solicitar_reserva"](area="quadra", data="2030-04-06", tool_context=tc)
    assert r["status"] == "reservada" and r["reserva"]["codigo"].startswith("RSV-")
    assert tc.confirmacoes_pedidas == [] and tc.actions.skip_summarization is False
    assert contar_reservas(db, "quadra", "2030-04-06", "101") == 1


async def test_solicitar_reserva_com_taxa_pede_confirmacao_e_nao_grava(db, f):
    tc = ctx()
    r = await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=tc)
    assert r["status"] == "aguardando_confirmacao"
    assert tc.confirmacoes_pedidas[0]["payload"] == {
        "acao": "reservar_area",
        "detalhes": {"area": "salao-de-festas", "area_nome": "Salão de festas", "data": "2030-04-20", "taxa": 150.0},
    }
    assert tc.actions.skip_summarization is True
    assert contar_reservas(db, "salao-de-festas", "2030-04-20") == 0


async def test_solicitar_reserva_so_grava_depois_da_aprovacao_no_sistema(db, f):
    tc = ctx()
    await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=tc)
    # Reexecutar sem aprovação registrada (ex.: o morador "diz" que confirmou) não grava.
    await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=tc)
    assert contar_reservas(db, "salao-de-festas", "2030-04-20") == 0
    _aprovar(db, "s1", tc)
    # Aprovado no banco, mas sem a retomada do Runner: continua sem gravar.
    r = await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=ctx())
    assert r["status"] == "aguardando_confirmacao"
    assert contar_reservas(db, "salao-de-festas", "2030-04-20") == 0
    retomada = ctx(retomada=True)  # o Runner reexecuta a MESMA chamada (mesmo function_call_id)
    r = await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=retomada)
    assert r["status"] == "reservada" and retomada.confirmacoes_pedidas == []
    await f["solicitar_reserva"](area="salao-de-festas", data="2030-04-20", tool_context=ctx(retomada=True))
    assert contar_reservas(db, "salao-de-festas", "2030-04-20", "101") == 1


async def test_solicitar_reserva_negada_nao_grava(db, f):
    tc = ctx()
    await f["solicitar_reserva"](area="churrasqueira", data="2030-04-20", tool_context=tc)
    _aprovar(db, "s1", tc, aprovado=False)
    r = await f["solicitar_reserva"](area="churrasqueira", data="2030-04-20", tool_context=ctx(retomada=False))
    assert r["status"] == "rejeitada"
    assert contar_reservas(db, "churrasqueira", "2030-04-20") == 0


async def test_solicitar_reserva_em_data_ocupada(db, f):
    tc = ctx("s1", "101", "fc-x")
    r = await f["solicitar_reserva"](area="salao-de-festas", data="2030-03-16", tool_context=tc)
    assert r["status"] == "indisponivel" and tc.confirmacoes_pedidas == []
    _sem_302(r)


async def test_cancelar_reserva_propria_e_alheia(db, f):
    alheia = await f["cancelar_reserva"](tool_context=ctx(), area="salao-de-festas", data="2030-03-16")
    assert alheia["status"] == "nao_encontrada"
    _sem_302(alheia)
    assert (await f["cancelar_reserva"](tool_context=ctx(), codigo="RSV-4821"))["status"] == "nao_encontrada"
    assert contar_reservas(db, "salao-de-festas", "2030-03-16", "302") == 1
    tc = ctx()
    propria = await f["cancelar_reserva"](tool_context=tc, area="quadra", data="2030-03-09")
    assert propria["status"] == "cancelada" and propria["reserva"]["codigo"] == "RSV-1377"
    assert tc.confirmacoes_pedidas == []


# --- Visitantes ---------------------------------------------------------------------

async def test_listar_meus_visitantes(f):
    assert await f["listar_meus_visitantes"](tool_context=ctx()) == {"visitantes": []}
    assert await f["listar_meus_visitantes"](tool_context=ctx("s2", "201")) == {
        "visitantes": [{"nome": "Paulo Nogueira", "data": "2030-03-23"}]
    }


async def test_autorizar_visitante_sempre_pede_confirmacao(db, f):
    tc = ctx(call_id="fc-v")
    r = await f["solicitar_autorizacao_visitante"](nome="Joana Ribeiro", data="2030-04-21", tool_context=tc)
    assert r["status"] == "aguardando_confirmacao"
    assert tc.confirmacoes_pedidas[0]["payload"] == {
        "acao": "autorizar_visitante", "detalhes": {"nome": "Joana Ribeiro", "data": "2030-04-21"}
    }
    assert await f["listar_meus_visitantes"](tool_context=ctx()) == {"visitantes": []}
    _aprovar(db, "s1", tc)
    r = await f["solicitar_autorizacao_visitante"](nome="Joana Ribeiro", data="2030-04-21", tool_context=ctx(call_id="fc-v", retomada=True))
    assert r == {"status": "autorizado", "visitante": {"nome": "Joana Ribeiro", "data": "2030-04-21"}}


async def test_autorizar_visitante_negado(db, f):
    tc = ctx(call_id="fc-v")
    await f["solicitar_autorizacao_visitante"](nome="Joana Ribeiro", data="2030-04-21", tool_context=tc)
    _aprovar(db, "s1", tc, aprovado=False)
    r = await f["solicitar_autorizacao_visitante"](nome="Joana Ribeiro", data="2030-04-21", tool_context=ctx(call_id="fc-v", retomada=False))
    assert r["status"] == "rejeitada"
    assert await f["listar_meus_visitantes"](tool_context=ctx()) == {"visitantes": []}


# --- Regulamento ----------------------------------------------------------------------

async def test_consultar_regulamento_devolve_so_o_trecho_relevante(f):
    r = await f["consultar_regulamento"](pergunta="Até que horas a piscina funciona aos domingos?")
    assert r["capitulo"] == "Capítulo IV: Piscina"
    assert any("das 9h às 20h" in t["texto"] for t in r["trechos"])
    texto = json.dumps(r, ensure_ascii=False)
    assert "Capítulo V" not in texto and "academia" not in texto.lower()
