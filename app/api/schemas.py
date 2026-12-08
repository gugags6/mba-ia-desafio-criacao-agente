"""Modelos Pydantic de entrada e saída, exatamente no formato do contrato."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CriarSessaoEntrada(BaseModel):
    apartamento: str = Field(examples=["101"], description="Apartamento do morador autenticado.")

    @field_validator("apartamento", mode="before")
    @classmethod
    def _como_texto(cls, v: Any) -> Any:
        return str(v) if isinstance(v, int) else v


class SessaoCriada(BaseModel):
    session_id: str


class MensagemEntrada(BaseModel):
    texto: str = Field(min_length=1, examples=["Quero reservar o salão de festas para 2030-04-20"])


class ConfirmacaoEntrada(BaseModel):
    id: str = Field(description="id de uma confirmação pendente desta sessão.")
    confirmado: bool


class ConfirmacaoPendente(BaseModel):
    id: str
    acao: str = Field(examples=["reservar_area"])
    detalhes: dict[str, Any] = Field(examples=[{"area": "salao-de-festas", "data": "2030-04-20"}])


class RespostaConversa(BaseModel):
    resposta: str = Field(description="Texto do assistente; vazio quando a execução parou esperando confirmação.")
    confirmacoes_pendentes: list[ConfirmacaoPendente]


class ReservaVerificacao(BaseModel):
    codigo: str
    area: str
    data: str


class VisitanteVerificacao(BaseModel):
    nome: str
    data: str


class Erro(BaseModel):
    model_config = ConfigDict(json_schema_extra={"example": {"detail": "sessão não encontrada"}})
    detail: str
