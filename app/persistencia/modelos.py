"""Registros lidos do banco (imutáveis)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Apartamento:
    numero: str
    morador: str


@dataclass(frozen=True)
class Area:
    id: str
    nome: str
    taxa: float

    @property
    def gera_cobranca(self) -> bool:
        return self.taxa > 0


@dataclass(frozen=True)
class Reserva:
    codigo: str
    apartamento: str
    area: str
    data: str
    status: str
    origem: str | None
    criada_em: str
    cancelada_em: str | None

    @classmethod
    def de_linha(cls, row: sqlite3.Row) -> Reserva:
        return cls(**{k: row[k] for k in row.keys()})


@dataclass(frozen=True)
class Visitante:
    id: int
    apartamento: str
    nome: str
    data: str
    origem: str | None
    criado_em: str

    @classmethod
    def de_linha(cls, row: sqlite3.Row) -> Visitante:
        return cls(**{k: row[k] for k in row.keys()})


@dataclass(frozen=True)
class Sessao:
    session_id: str
    apartamento: str
    criada_em: str


@dataclass(frozen=True)
class Confirmacao:
    id: str
    session_id: str
    acao: str
    detalhes: dict[str, Any]
    call_id: str | None
    invocation_id: str | None
    status: str
    criada_em: str
    respondida_em: str | None

    @classmethod
    def de_linha(cls, row: sqlite3.Row) -> Confirmacao:
        dados = {k: row[k] for k in row.keys()}
        dados["detalhes"] = json.loads(dados["detalhes"])
        return cls(**dados)
