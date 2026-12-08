"""Garantia 3: nada se perde no reinício (dados, sessões, eventos e pendências)."""

import pytest
from google.adk.events.event import Event
from google.genai import types

from app.assistente.sessoes import CHAVE_APARTAMENTO, GerenciadorSessoes
from app.dominio.catalogo import CatalogoService
from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.contexto import resolver_contexto
from app.dominio.operacoes import OperacoesMorador
from app.dominio.sessoes import SessoesService
from app.dominio.validacao import DadoInvalido
from app.persistencia.carga_inicial import inicializar
from app.persistencia.db import Database
from app.persistencia.sessoes_adk import criar_session_service


class Sistema:
    """Tudo o que a API cria na subida; instanciar de novo = reiniciar o processo."""

    def __init__(self, dir_dados, dados_dir):
        self.db = Database(dir_dados / "aurora.db")
        inicializar(self.db, dados_dir)
        self.session_service = criar_session_service(dir_dados / "sessions.db")
        self.sessoes = SessoesService(self.db)
        self.gerenciador = GerenciadorSessoes(
            self.session_service, self.sessoes, CatalogoService(self.db), "residencial_aurora"
        )
        self.ops = OperacoesMorador(self.db)
        self.confirmacoes = ConfirmacoesService(self.db)

    async def fechar(self):
        await self.session_service.close()


def _evento(texto: str, autor: str = "user") -> Event:
    return Event(
        invocation_id="inv",
        author=autor,
        content=types.Content(role="user" if autor == "user" else "model", parts=[types.Part(text=texto)]),
    )


async def test_mesma_sessao_continua_apos_reinicio(tmp_path, dados_dir):
    antes = Sistema(tmp_path, dados_dir)
    session_id = await antes.gerenciador.criar("101")
    sessao = await antes.gerenciador.obter(session_id)
    await antes.session_service.append_event(sessao, _evento("Reserve a quadra"))
    await antes.session_service.append_event(sessao, _evento("Feito", autor="reservas_agent"))
    ctx = resolver_contexto(antes.sessoes, session_id)
    antes.ops.solicitar_reserva(ctx, "quadra", "2030-04-06", call_id="fc-q")
    antes.ops.cancelar_reserva(ctx, codigo="RSV-1377")
    eventos_antes = [e.model_dump(mode="json") for e in (await antes.gerenciador.obter(session_id)).events]
    await antes.fechar()

    depois = Sistema(tmp_path, dados_dir)  # "reinício"
    sessao = await depois.gerenciador.obter(session_id)
    assert sessao is not None and sessao.id == session_id
    assert sessao.state[CHAVE_APARTAMENTO] == "101"
    assert [e.model_dump(mode="json") for e in sessao.events] == eventos_antes
    assert resolver_contexto(depois.sessoes, session_id, sessao.state[CHAVE_APARTAMENTO]).apartamento == "101"
    reservas = depois.ops.minhas_reservas(resolver_contexto(depois.sessoes, session_id))["reservas"]
    assert [(r["area"], r["data"]) for r in reservas] == [("quadra", "2030-04-06")]
    # Novas mensagens continuam sendo gravadas na mesma sessão.
    await depois.session_service.append_event(sessao, _evento("Quais são as minhas reservas?"))
    assert len((await depois.gerenciador.obter(session_id)).events) == len(eventos_antes) + 1
    await depois.fechar()


async def test_confirmacao_pendente_sobrevive_ao_reinicio_e_executa_uma_vez(tmp_path, dados_dir):
    antes = Sistema(tmp_path, dados_dir)
    session_id = await antes.gerenciador.criar("101")
    ctx = resolver_contexto(antes.sessoes, session_id)
    r = antes.ops.solicitar_reserva(ctx, "salao-de-festas", "2030-04-20", call_id="fc-1")
    antes.confirmacoes.registrar(id="conf-1", session_id=session_id, acao=r["acao"], detalhes=r["detalhes"], call_id="fc-1")
    await antes.fechar()

    depois = Sistema(tmp_path, dados_dir)
    assert [c.id for c in depois.confirmacoes.pendentes(session_id)] == ["conf-1"]
    assert depois.confirmacoes.responder(session_id, "conf-1", True) is not None
    ctx = resolver_contexto(depois.sessoes, session_id)
    r = depois.ops.solicitar_reserva(ctx, "salao-de-festas", "2030-04-20", call_id="fc-1", confirmacao_runtime=True)
    assert r["status"] == "reservada"
    assert depois.confirmacoes.responder(session_id, "conf-1", True) is None
    await depois.fechar()

    terceiro = Sistema(tmp_path, dados_dir)
    datas = [x["data"] for x in terceiro.ops.minhas_reservas(resolver_contexto(terceiro.sessoes, session_id))["reservas"]]
    assert datas.count("2030-04-20") == 1
    await terceiro.fechar()


async def test_sessao_inexistente_e_apartamento_invalido(tmp_path, dados_dir):
    s = Sistema(tmp_path, dados_dir)
    assert await s.gerenciador.obter("sessao-inexistente") is None
    with pytest.raises(DadoInvalido):
        await s.gerenciador.criar("999")
    await s.fechar()
