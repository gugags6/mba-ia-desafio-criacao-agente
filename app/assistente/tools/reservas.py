"""Tools do especialista de reservas.

Nenhuma tool recebe apartamento: ele vem da sessão (ver tools/contexto.py).
Reservar área com taxa passa pelo mecanismo de confirmação do sistema.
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


def criar_tools_reservas(servicos: Servicos) -> list[FunctionTool]:
    ops = servicos.operacoes

    async def listar_minhas_reservas(tool_context: ToolContext) -> dict:
        """Lista as reservas ativas do apartamento do morador desta sessão.

        Returns:
            {"reservas": [{"codigo", "area", "area_nome", "data"}]}
        """
        return await executar_no_contexto(servicos, tool_context, ops.minhas_reservas)

    async def verificar_disponibilidade(area: str, data: str, tool_context: ToolContext) -> dict:
        """Informa se uma área comum está livre ou ocupada numa data. Não revela de quem é a reserva.

        Args:
            area: id ou nome da área (salao-de-festas, churrasqueira ou quadra).
            data: data no formato AAAA-MM-DD.

        Returns:
            {"area", "data", "disponivel": true|false} ou {"status": "dado_invalido", ...}
        """
        return await executar_no_contexto(
            servicos, tool_context, lambda ctx: ops.disponibilidade(ctx, area, data)
        )

    async def solicitar_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
        """Reserva uma área comum para o apartamento do morador desta sessão.

        Áreas com taxa geram cobrança e ficam pendentes até o morador confirmar pelo
        aplicativo; áreas sem taxa são reservadas na hora. Nunca diga que a reserva
        foi feita a menos que o status retornado seja "reservada".

        Args:
            area: id ou nome da área (salao-de-festas, churrasqueira ou quadra).
            data: data no formato AAAA-MM-DD.

        Returns:
            {"status": "reservada" | "aguardando_confirmacao" | "rejeitada" |
             "indisponivel" | "dado_invalido", ...}
        """
        call_id = tool_context.function_call_id
        runtime = confirmacao_do_runtime(tool_context)
        resultado = await executar_no_contexto(
            servicos, tool_context, lambda ctx: ops.solicitar_reserva(ctx, area, data, call_id=call_id, confirmacao_runtime=runtime)
        )
        return pedir_confirmacao_se_preciso(resultado, tool_context)

    async def cancelar_reserva(
        tool_context: ToolContext,
        codigo: str | None = None,
        area: str | None = None,
        data: str | None = None,
    ) -> dict:
        """Cancela uma reserva ativa do apartamento do morador desta sessão (sem confirmação).

        Informe o código da reserva, ou a área e/ou a data. Só reservas do próprio
        apartamento podem ser canceladas.

        Args:
            codigo: código da reserva (ex.: RSV-1377), se conhecido.
            area: id ou nome da área.
            data: data da reserva no formato AAAA-MM-DD.

        Returns:
            {"status": "cancelada" | "nao_encontrada" | "ambigua" | "dado_invalido", ...}
        """
        return await executar_no_contexto(
            servicos,
            tool_context,
            lambda ctx: ops.cancelar_reserva(ctx, codigo=codigo, area_id=area, data=data),
        )

    return [
        FunctionTool(listar_minhas_reservas),
        FunctionTool(verificar_disponibilidade),
        FunctionTool(solicitar_reserva),
        FunctionTool(cancelar_reserva),
    ]
