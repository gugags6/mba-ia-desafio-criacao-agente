"""Ponte entre o ToolContext do ADK e o contexto autenticado do domínio (Garantia 2).

O apartamento NUNCA é argumento de tool. Ele é resolvido a partir de
`tool_context.session.id` — preenchido pelo Runner com a sessão da requisição,
fora do alcance do modelo — no vínculo imutável gravado na criação da sessão.
A cópia no state da sessão do ADK só é conferida.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, TypeVar

from google.adk.tools.tool_context import ToolContext

from app.assistente.servicos import Servicos
from app.assistente.sessoes import CHAVE_APARTAMENTO
from app.dominio.contexto import ContextoInvalido, ContextoMorador, resolver_contexto

T = TypeVar("T")

SESSAO_INVALIDA = {
    "status": "sessao_invalida",
    "mensagem": "Não foi possível identificar o apartamento desta sessão. Nenhuma ação foi executada.",
}


def contexto_do_morador(servicos: Servicos, tool_context: ToolContext) -> ContextoMorador:
    """Levanta ContextoInvalido se a sessão não existe ou o state diverge do vínculo gravado."""
    return resolver_contexto(
        servicos.sessoes,
        tool_context.session.id,
        tool_context.state.get(CHAVE_APARTAMENTO),
    )


async def executar_no_contexto(
    servicos: Servicos,
    tool_context: ToolContext,
    operacao: Callable[[ContextoMorador], dict[str, Any]],
) -> dict[str, Any]:
    """Resolve o contexto e roda a operação de domínio (SQLite) fora do event loop."""
    try:
        ctx = await asyncio.to_thread(contexto_do_morador, servicos, tool_context)
    except ContextoInvalido:
        return dict(SESSAO_INVALIDA)
    return await asyncio.to_thread(operacao, ctx)


def confirmacao_do_runtime(tool_context: ToolContext) -> bool | None:
    """A ToolConfirmation que o Runner entrega ao retomar esta chamada (None se não há)."""
    confirmacao = tool_context.tool_confirmation
    return None if confirmacao is None else bool(confirmacao.confirmed)


def pedir_confirmacao_se_preciso(resultado: dict[str, Any], tool_context: ToolContext) -> dict[str, Any]:
    """Garantia 1: converte `requer_confirmacao` do domínio num pedido de confirmação do ADK.

    O ADK emite um evento `adk_request_confirmation` (lido pela API para criar a
    pendência) e a execução para. Quando a rota de confirmações responder, o
    Runner reexecuta esta mesma chamada de tool; o domínio então consulta o banco
    para saber se ela foi aprovada. Nada aqui executa a ação.
    """
    if resultado.get("status") != "requer_confirmacao":
        return resultado
    tool_context.request_confirmation(
        hint="Confirme pelo aplicativo (rota de confirmações) para executar esta ação.",
        payload={"acao": resultado["acao"], "detalhes": resultado["detalhes"]},
    )
    # Sem resumo do modelo: a resposta da API sai vazia e a pendência aparece em confirmacoes_pendentes.
    tool_context.actions.skip_summarization = True
    return {
        "status": "aguardando_confirmacao",
        "acao": resultado["acao"],
        "detalhes": resultado["detalhes"],
        "mensagem": "Ação pendente de confirmação pelo sistema. Nada foi executado ainda.",
    }
