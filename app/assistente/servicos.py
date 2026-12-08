"""Serviços de negócio usados pelas tools e pela API (injetados nas fábricas)."""

from __future__ import annotations

from dataclasses import dataclass

from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.operacoes import OperacoesMorador
from app.dominio.regulamento import RegulamentoService, regulamento_padrao
from app.dominio.reservas import ReservasService
from app.dominio.sessoes import SessoesService
from app.dominio.visitantes import VisitantesService
from app.persistencia.db import Database


@dataclass(frozen=True)
class Servicos:
    sessoes: SessoesService
    operacoes: OperacoesMorador
    regulamento: RegulamentoService
    confirmacoes: ConfirmacoesService
    reservas: ReservasService
    visitantes: VisitantesService

    @classmethod
    def de_banco(cls, db: Database, regulamento: RegulamentoService | None = None) -> Servicos:
        return cls(
            sessoes=SessoesService(db),
            operacoes=OperacoesMorador(db),
            regulamento=regulamento or regulamento_padrao(),
            confirmacoes=ConfirmacoesService(db),
            reservas=ReservasService(db),
            visitantes=VisitantesService(db),
        )
