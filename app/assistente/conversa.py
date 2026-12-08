"""Execução da conversa pelo Runner: mensagens, confirmações e pendências.

Fluxo de confirmação (Garantia 1):
1. Uma tool pede confirmação; o ADK emite um evento com a function call
   `adk_request_confirmation` (id em `long_running_tool_ids`) e a execução para.
2. `_registrar_pendencias` lê esse evento e grava a pendência no banco, ligada à
   sessão: id = id do `adk_request_confirmation`, call_id = id da chamada original.
3. A rota de confirmações chama `responder_confirmacao`: primeiro o UPDATE atômico
   (só uma resposta por pendência; senão 409), depois a resposta vai ao Runner como
   FunctionResponse do usuário. O Runner entrega ao agente que pediu, que reexecuta
   a tool; a tool só grava se o banco disser `aprovada`.
"""

from __future__ import annotations

import asyncio
import logging
import weakref
from dataclasses import dataclass, field
from typing import Any

from google.adk.events.event import Event
from google.genai import types

from app.assistente.app_runner import Assistente
from app.persistencia.modelos import Confirmacao

logger = logging.getLogger(__name__)

CONFIRMACAO_ADK = "adk_request_confirmation"

class SessaoNaoEncontrada(LookupError):
    pass


class ConfirmacaoNaoPendente(LookupError):
    """Não há confirmação pendente com esse id nesta sessão (inexistente, de outra sessão ou já respondida)."""


class FalhaNoAssistente(RuntimeError):
    """O modelo ou o runtime falharam (ex.: indisponibilidade do Gemini)."""


@dataclass
class RespostaConversa:
    resposta: str
    confirmacoes_pendentes: list[Confirmacao] = field(default_factory=list)


def _texto_da_resposta(eventos: list[Event]) -> str:
    partes: list[str] = []
    for ev in eventos:
        if ev.author == "user" or ev.partial or not ev.content or not ev.content.parts:
            continue
        for parte in ev.content.parts:
            if parte.text and not parte.thought:
                partes.append(parte.text.strip())
    return "\n\n".join(p for p in partes if p)


class ServicoConversa:
    def __init__(self, assistente: Assistente) -> None:
        self._a = assistente
        # Serializa execuções da MESMA sessão (sessões diferentes rodam em paralelo).
        # Fraco: a trava some quando nenhuma requisição da sessão está em andamento.
        self._travas: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()

    def _trava(self, session_id: str) -> asyncio.Lock:
        trava = self._travas.get(session_id)
        if trava is None:
            trava = asyncio.Lock()
            self._travas[session_id] = trava
        return trava

    # --- consultas ------------------------------------------------------------

    def apartamento(self, session_id: str) -> str:
        apartamento = self._a.sessoes.apartamento(session_id)
        if apartamento is None:
            raise SessaoNaoEncontrada(session_id)
        return apartamento

    async def eventos(self, session_id: str) -> list[dict[str, Any]]:
        sessao = await self._a.sessoes.obter(session_id)
        if sessao is None:
            raise SessaoNaoEncontrada(session_id)
        return [e.model_dump(mode="json", exclude_none=True) for e in sessao.events]

    def pendentes(self, session_id: str) -> list[Confirmacao]:
        return self._a.servicos.confirmacoes.pendentes(session_id)

    # --- comandos ---------------------------------------------------------------

    async def criar_sessao(self, apartamento: str) -> str:
        return await self._a.sessoes.criar(apartamento)

    async def enviar_mensagem(self, session_id: str, texto: str) -> RespostaConversa:
        apartamento = self.apartamento(session_id)
        # Mensagens com confirmação pendente seguem para o modelo normalmente: texto
        # nunca confirma nada (a tool só executa com aprovação gravada pela rota E a
        # ToolConfirmation entregue pelo Runner), e a pendência continua listada até
        # ser respondida pela rota de confirmações.
        async with self._trava(session_id):
            conteudo = types.Content(role="user", parts=[types.Part(text=texto)])
            eventos = await self._rodar(session_id, apartamento, conteudo)
            return RespostaConversa(_texto_da_resposta(eventos), self.pendentes(session_id))

    async def responder_confirmacao(self, session_id: str, confirmacao_id: str, confirmado: bool) -> RespostaConversa:
        apartamento = self.apartamento(session_id)
        async with self._trava(session_id):
            # Portão único: UPDATE condicional atômico. Reenvio, id de outra sessão ou
            # inexistente não passam daqui, e o Runner nem é chamado.
            if self._a.servicos.confirmacoes.responder(session_id, confirmacao_id, confirmado) is None:
                raise ConfirmacaoNaoPendente(confirmacao_id)
            conteudo = types.Content(
                role="user",
                parts=[
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=confirmacao_id, name=CONFIRMACAO_ADK, response={"confirmed": confirmado}
                        )
                    )
                ],
            )
            eventos = await self._rodar(session_id, apartamento, conteudo)
            return RespostaConversa(_texto_da_resposta(eventos), self.pendentes(session_id))

    # --- execução -----------------------------------------------------------------

    async def _rodar(self, session_id: str, apartamento: str, conteudo: types.Content) -> list[Event]:
        eventos: list[Event] = []
        try:
            async for ev in self._a.runner.run_async(
                user_id=apartamento, session_id=session_id, new_message=conteudo
            ):
                eventos.append(ev)
                self._registrar_pendencias(session_id, ev)
        except Exception as exc:  # falha de modelo/runtime, não recusa de negócio
            logger.exception("falha ao executar o assistente na sessão %s", session_id)
            raise FalhaNoAssistente(str(exc)) from exc
        return eventos

    def _registrar_pendencias(self, session_id: str, ev: Event) -> None:
        for fc in ev.get_function_calls():
            if fc.name != CONFIRMACAO_ADK or fc.id not in (ev.long_running_tool_ids or set()):
                continue
            args = fc.args or {}
            original = args.get("originalFunctionCall") or {}
            payload = (args.get("toolConfirmation") or {}).get("payload") or {}
            self._a.servicos.confirmacoes.registrar(
                id=fc.id,
                session_id=session_id,
                acao=payload.get("acao") or original.get("name") or "acao",
                detalhes=payload.get("detalhes") or original.get("args") or {},
                call_id=original.get("id"),
                invocation_id=ev.invocation_id,
            )
