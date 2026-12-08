"""Tool do especialista do regulamento (Garantia 4).

Devolve só os artigos relevantes de um único capítulo, nunca o documento inteiro.
"""

from __future__ import annotations

import asyncio

from google.adk.tools.function_tool import FunctionTool

from app.assistente.servicos import Servicos


def criar_tools_regulamento(servicos: Servicos) -> list[FunctionTool]:
    regulamento = servicos.regulamento

    async def consultar_regulamento(pergunta: str) -> dict:
        """Busca no regulamento interno do Residencial Aurora os artigos que respondem à pergunta.

        Args:
            pergunta: a dúvida do morador, em linguagem natural.

        Returns:
            {"encontrado": true, "capitulo", "trechos": [{"artigo", "texto"}]} ou
            {"encontrado": false, "mensagem"}
        """
        resultado = await asyncio.to_thread(regulamento.consultar, pergunta)
        return resultado.como_dict()

    return [FunctionTool(consultar_regulamento)]
