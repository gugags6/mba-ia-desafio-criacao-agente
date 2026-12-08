"""Serviço de visitantes autorizados (sempre filtrado pelo apartamento do chamador)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal

from app.dominio.validacao import normalizar_nome, validar_data
from app.persistencia.db import Database
from app.persistencia.modelos import Visitante
from app.persistencia.repositorios import visitantes as repo


@dataclass(frozen=True)
class ResultadoAutorizacao:
    status: Literal["autorizado", "ja_autorizado"]
    visitante: Visitante


class VisitantesService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def listar(self, apartamento: str) -> list[Visitante]:
        with self._db.conexao() as conn:
            return repo.listar_do_apartamento(conn, apartamento)

    def autorizar(
        self, apartamento: str, nome: str, data: str, *, origem: str | None = None
    ) -> ResultadoAutorizacao:
        """Grava a autorização. Idempotente por `origem` e por (apartamento, nome, data)."""
        nome = normalizar_nome(nome)
        data = validar_data(data)
        try:
            with self._db.transacao() as conn:
                if origem is not None and (existente := repo.obter_por_origem(conn, origem)):
                    return ResultadoAutorizacao("autorizado", existente)
                if existente := repo.obter_por_chave(conn, apartamento, nome, data):
                    return ResultadoAutorizacao("ja_autorizado", existente)
                novo_id = repo.inserir(
                    conn, apartamento=apartamento, nome=nome, data=data, origem=origem
                )
                return ResultadoAutorizacao("autorizado", repo.obter(conn, novo_id))
        except sqlite3.IntegrityError:
            # Corrida com outra gravação idêntica: devolve o que já está gravado.
            with self._db.conexao() as conn:
                existente = (origem and repo.obter_por_origem(conn, origem)) or repo.obter_por_chave(
                    conn, apartamento, nome, data
                )
            if existente is None:
                raise
            return ResultadoAutorizacao("ja_autorizado", existente)
