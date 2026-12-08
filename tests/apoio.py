"""Apoio aos testes de tools/agentes: ToolContext falso e modelo roteirizado (sem Gemini)."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import PrivateAttr


@dataclass
class ToolContextFalso:
    """Imita os atributos de google.adk.tools.ToolContext usados pelas tools."""

    session_id: str
    state: dict[str, Any] = field(default_factory=dict)
    function_call_id: str | None = "fc-1"
    confirmacoes_pedidas: list[dict[str, Any]] = field(default_factory=list)
    # O que o Runner entrega ao retomar a chamada (None = não é retomada).
    tool_confirmation: Any = None

    def __post_init__(self) -> None:
        self.session = SimpleNamespace(id=self.session_id)
        self.actions = SimpleNamespace(skip_summarization=False)

    def request_confirmation(self, *, hint: str | None = None, payload: Any = None) -> None:
        self.confirmacoes_pedidas.append({"hint": hint, "payload": payload})


def chamada(nome: str, /, **args: Any) -> LlmResponse:
    return LlmResponse(
        content=types.Content(role="model", parts=[types.Part(function_call=types.FunctionCall(name=nome, args=args))])
    )


def texto(t: str) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=t)]))


Passo = LlmResponse | Callable[[LlmRequest], LlmResponse]


class ModeloRoteirizado(BaseLlm):
    """Devolve, a cada chamada ao modelo, o próximo passo do roteiro."""

    model: str = "roteirizado"
    _roteiro: list[Passo] = PrivateAttr(default_factory=list)
    requisicoes: list[LlmRequest] = []

    def __init__(self, roteiro: list[Passo], **kw: Any) -> None:
        super().__init__(**kw)
        self._roteiro = list(roteiro)
        self.requisicoes = []

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.requisicoes.append(llm_request)
        if not self._roteiro:
            raise AssertionError("modelo chamado mais vezes que o roteiro previa")
        passo = self._roteiro.pop(0)
        yield passo(llm_request) if callable(passo) else passo

    @property
    def restante(self) -> int:
        return len(self._roteiro)


def agente_da_requisicao(llm_request: LlmRequest) -> str | None:
    import re

    m = re.search(r'Your internal name is "([^"]+)"', llm_request.config.system_instruction or "")
    return m.group(1) if m else None


def de(agente: str, resposta: LlmResponse) -> Callable[[LlmRequest], LlmResponse]:
    """Passo de roteiro que só vale se quem chamou o modelo foi `agente`."""

    def passo(llm_request: LlmRequest) -> LlmResponse:
        quem = agente_da_requisicao(llm_request)
        assert quem == agente, f"esperava {agente}, mas quem chamou o modelo foi {quem}"
        return resposta

    return passo


def transferir(de_agente: str, para: str) -> Callable[[LlmRequest], LlmResponse]:
    return de(de_agente, chamada("transfer_to_agent", agent_name=para))
