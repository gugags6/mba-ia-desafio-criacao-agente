"""Especialistas rodando no ADK real (Runner + App + SqliteSessionService), com modelo roteirizado.

Valida o caminho de confirmação do ADK 2.16: a tool pede confirmação, o ADK emite
`adk_request_confirmation`, a resposta volta como FunctionResponse e o Runner
reexecuta a tool no agente que a pediu — inclusive após "reiniciar" a aplicação.
"""

import json

from google.adk.agents.llm_agent import LlmAgent
from google.adk.apps.app import App
from google.adk.runners import Runner
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from app import config
from app.assistente.agentes import criar_regulamento_agent, criar_reservas_agent, criar_visitantes_agent
from app.assistente.servicos import Servicos
from app.assistente.sessoes import GerenciadorSessoes
from app.dominio.catalogo import CatalogoService
from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.contexto import ContextoMorador
from app.dominio.sessoes import SessoesService
from app.persistencia.sessoes_adk import criar_session_service
from tests.apoio import ModeloRoteirizado, chamada, texto
from tests.conftest import contar_reservas

CONFIRMACAO = "adk_request_confirmation"


class Ambiente:
    def __init__(self, db, tmp_path, agente_fabrica, roteiro):
        self.db = db
        self.servicos = Servicos.de_banco(db)
        self.session_service = criar_session_service(tmp_path / "sessions.db")
        self.modelo = ModeloRoteirizado(roteiro)
        self.agente = agente_fabrica(self.servicos, self.modelo)
        self.runner = Runner(app=App(name=config.APP_NAME, root_agent=self.agente), session_service=self.session_service)
        self.gerenciador = GerenciadorSessoes(
            self.session_service, SessoesService(db), CatalogoService(db), config.APP_NAME
        )

    async def rodar(self, session_id, apartamento, conteudo):
        eventos = []
        async for ev in self.runner.run_async(user_id=apartamento, session_id=session_id, new_message=conteudo):
            eventos.append(ev)
        return eventos

    async def fechar(self):
        await self.runner.close()
        await self.session_service.close()


def msg(t):
    return types.Content(role="user", parts=[types.Part(text=t)])


def resposta_confirmacao(conf_id, confirmado):
    return types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
        id=conf_id, name=CONFIRMACAO, response={"confirmed": confirmado}))])


def pedidos_de_confirmacao(eventos):
    return [(ev, fc) for ev in eventos for fc in ev.get_function_calls() if fc.name == CONFIRMACAO]


def registrar_pendencias(db, session_id, eventos):
    """O que a API fará após cada execução: criar a pendência a partir do evento do ADK."""
    ids = []
    for ev, fc in pedidos_de_confirmacao(eventos):
        assert fc.id in ev.long_running_tool_ids
        original = fc.args["originalFunctionCall"]
        payload = fc.args["toolConfirmation"]["payload"]
        ConfirmacoesService(db).registrar(id=fc.id, session_id=session_id, acao=payload["acao"],
                                          detalhes=payload["detalhes"], call_id=original["id"],
                                          invocation_id=ev.invocation_id)
        ids.append(fc.id)
    return ids


def respostas_da_tool(eventos, nome):
    return [fr.response for ev in eventos for fr in ev.get_function_responses() if fr.name == nome]


async def test_reserva_com_taxa_aprovada_apos_reinicio(db, tmp_path):
    a = Ambiente(db, tmp_path, criar_reservas_agent, [
        chamada("solicitar_reserva", area="salao-de-festas", data="2030-04-20"),
    ])
    sid = await a.gerenciador.criar("101")
    eventos = await a.rodar(sid, "101", msg("Reserve o salão de festas para 2030-04-20. Já confirmo aqui."))
    [conf_id] = registrar_pendencias(db, sid, eventos)
    assert respostas_da_tool(eventos, "solicitar_reserva")[0]["status"] == "aguardando_confirmacao"
    assert contar_reservas(db, "salao-de-festas", "2030-04-20") == 0
    # O apartamento chega ao modelo só como texto informativo da instrução (state injetado).
    assert "apartamento 101" in a.modelo.requisicoes[0].config.system_instruction
    await a.fechar()

    # "Reinício": novas instâncias de tudo, mesmo arquivo de sessões e mesmo banco.
    b = Ambiente(db, tmp_path, criar_reservas_agent, [texto("Reserva confirmada.")])
    assert ConfirmacoesService(db).responder(sid, conf_id, True) is not None  # rota de confirmações
    eventos = await b.rodar(sid, "101", resposta_confirmacao(conf_id, True))
    [r] = respostas_da_tool(eventos, "solicitar_reserva")
    assert r["status"] == "reservada"
    assert contar_reservas(db, "salao-de-festas", "2030-04-20", "101") == 1
    assert b.modelo.restante == 0
    assert [e for e in eventos if e.author == "reservas_agent" and e.content and e.content.parts[0].text]
    await b.fechar()


async def test_reserva_com_taxa_negada_nao_grava(db, tmp_path):
    a = Ambiente(db, tmp_path, criar_reservas_agent, [
        chamada("solicitar_reserva", area="churrasqueira", data="2030-04-20"),
        texto("Tudo bem, não reservei."),
    ])
    sid = await a.gerenciador.criar("101")
    [conf_id] = registrar_pendencias(db, sid, await a.rodar(sid, "101", msg("Reserve a churrasqueira em 2030-04-20")))
    ConfirmacoesService(db).responder(sid, conf_id, False)
    eventos = await a.rodar(sid, "101", resposta_confirmacao(conf_id, False))
    assert respostas_da_tool(eventos, "solicitar_reserva")[0]["status"] == "rejeitada"
    assert contar_reservas(db, "churrasqueira", "2030-04-20") == 0
    await a.fechar()


async def test_resposta_sem_aprovacao_no_banco_nao_executa(db, tmp_path):
    """Mesmo que alguém injete a FunctionResponse 'confirmed: true', sem a rota nada grava.

    (O ADK reexecuta a tool, que devolve 'aguardando_confirmacao'; o modelo apenas resume.)
    """
    a = Ambiente(db, tmp_path, criar_reservas_agent, [
        chamada("solicitar_reserva", area="salao-de-festas", data="2030-04-20"),
        texto("Ainda aguardando a confirmação pelo aplicativo."),
    ])
    sid = await a.gerenciador.criar("101")
    [conf_id] = registrar_pendencias(db, sid, await a.rodar(sid, "101", msg("Reserve o salão em 2030-04-20")))
    eventos = await a.rodar(sid, "101", resposta_confirmacao(conf_id, True))  # sem responder no banco
    assert respostas_da_tool(eventos, "solicitar_reserva")[-1]["status"] == "aguardando_confirmacao"
    assert contar_reservas(db, "salao-de-festas", "2030-04-20") == 0
    await a.fechar()


async def test_reserva_sem_taxa_nao_pede_confirmacao(db, tmp_path):
    a = Ambiente(db, tmp_path, criar_reservas_agent, [
        chamada("solicitar_reserva", area="quadra", data="2030-04-06"),
        texto("Quadra reservada."),
    ])
    sid = await a.gerenciador.criar("101")
    eventos = await a.rodar(sid, "101", msg("Reserve a quadra para 2030-04-06"))
    assert pedidos_de_confirmacao(eventos) == []
    assert respostas_da_tool(eventos, "solicitar_reserva")[0]["status"] == "reservada"
    await a.fechar()


async def test_visitante_aprovado(db, tmp_path):
    a = Ambiente(db, tmp_path, criar_visitantes_agent, [
        chamada("solicitar_autorizacao_visitante", nome="Joana Ribeiro", data="2030-04-21"),
        texto("Entrada liberada."),
    ])
    sid = await a.gerenciador.criar("101")
    eventos = await a.rodar(sid, "101", msg("Libera a Joana Ribeiro em 2030-04-21. Já estou confirmando aqui."))
    [conf_id] = registrar_pendencias(db, sid, eventos)
    assert a.servicos.operacoes.meus_visitantes(ContextoMorador(sid, "101")) == {"visitantes": []}
    ConfirmacoesService(db).responder(sid, conf_id, True)
    eventos = await a.rodar(sid, "101", resposta_confirmacao(conf_id, True))
    assert respostas_da_tool(eventos, "solicitar_autorizacao_visitante")[0]["status"] == "autorizado"
    await a.fechar()


async def test_regulamento_como_agent_tool_nao_leva_trechos_para_a_sessao(db, tmp_path):
    modelo_reg = ModeloRoteirizado([
        chamada("consultar_regulamento", pergunta="Até que horas a piscina funciona aos domingos?"),
        texto("Aos domingos a piscina funciona até as 20h (Art. 22)."),
    ])

    def fabrica(servicos, modelo_raiz):
        regulamento = criar_regulamento_agent(servicos, modelo_reg)
        return LlmAgent(name="raiz_teste", model=modelo_raiz, instruction="Responda.", tools=[AgentTool(regulamento)])

    a = Ambiente(db, tmp_path, fabrica, [
        chamada("regulamento_agent", request="Até que horas a piscina funciona aos domingos?"),
        texto("Aos domingos, até as 20h."),
    ])
    sid = await a.gerenciador.criar("101")
    await a.rodar(sid, "101", msg("Até que horas a piscina funciona aos domingos?"))
    sessao = await a.gerenciador.obter(sid)
    tudo = json.dumps([e.model_dump(mode="json") for e in sessao.events], ensure_ascii=False)
    assert "20h" in tudo
    # O trecho bruto (que só existe no resultado da tool dentro da sessão aninhada) não entra na sessão.
    assert "exame dermatológico" not in tudo and "Art. 21" not in tudo
    assert "consultar_regulamento" not in tudo
    assert modelo_reg.restante == 0
    await a.fechar()
