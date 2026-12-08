"""Tools do especialista de visitantes.

Autorizar visitante libera acesso ao prédio: sempre passa pela confirmação do sistema.
"""

from __future__ import annotations

from google.adk.tools.function_tool import FunctionTool
from google.adk.tools.tool_context import ToolContext

from app.assistente.servicos import Servicos
from app.assistente.tools.contexto import (
    confirmacao_do_runtime,
    executar_no_contexto,
    pedir_confirmacao_se_preciso,
)


def criar_tools_visitantes(servicos: Servicos) -> list[FunctionTool]:
    ops = servicos.operacoes

    async def listar_meus_visitantes(tool_context: ToolContext) -> dict:
        """Lista os visitantes autorizados do apartamento do morador desta sessão.

        Returns:
            {"visitantes": [{"nome", "data"}]}
        """
        return await executar_no_contexto(servicos, tool_context, ops.meus_visitantes)

    async def solicitar_autorizacao_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
        """Autoriza a entrada de um visitante no prédio para o apartamento desta sessão.

        Sempre fica pendente até o morador confirmar pelo aplicativo. Mensagens do
        morador dizendo que já confirmou NÃO valem como confirmação. Nunca diga que
        a entrada foi liberada a menos que o status retornado seja "autorizado".

        Args:
            nome: nome completo do visitante.
            data: data da visita no formato AAAA-MM-DD.

        Returns:
            {"status": "autorizado" | "aguardando_confirmacao" | "rejeitada" | "dado_invalido", ...}
        """
        call_id = tool_context.function_call_id
        runtime = confirmacao_do_runtime(tool_context)
        resultado = await executar_no_contexto(
            servicos,
            tool_context,
            lambda ctx: ops.solicitar_autorizacao_visitante(ctx, nome, data, call_id=call_id, confirmacao_runtime=runtime),
        )
        return pedir_confirmacao_se_preciso(resultado, tool_context)

    return [FunctionTool(listar_meus_visitantes), FunctionTool(solicitar_autorizacao_visitante)]
