"""Serviço de confirmações (Garantia 1).

Uma confirmação pertence a uma sessão e só pode ser respondida uma vez. A
resposta é gravada por um UPDATE condicional atômico; quem chega depois (reenvio,
id de outra sessão, id inexistente) recebe None, e o chamador responde 409 sem
executar nada.
"""

from __future__ import annotations

from typing import Any

from app.persistencia.db import Database
from app.persistencia.modelos import Confirmacao
from app.persistencia.repositorios import confirmacoes as repo


class ConfirmacoesService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def registrar(
        self,
        *,
        id: str,
        session_id: str,
        acao: str,
        detalhes: dict[str, Any],
        call_id: str | None = None,
        invocation_id: str | None = None,
    ) -> Confirmacao:
        with self._db.transacao() as conn:
            if (existente := repo.obter(conn, id)) is not None:
                return existente  # registrar o mesmo pedido duas vezes é inofensivo
            repo.inserir(
                conn,
                id=id,
                session_id=session_id,
                acao=acao,
                detalhes=detalhes,
                call_id=call_id,
                invocation_id=invocation_id,
            )
            return repo.obter(conn, id)

    def da_chamada(self, session_id: str, call_id: str) -> Confirmacao | None:
        """Confirmação pedida pela chamada de tool `call_id` nesta sessão (ou None)."""
        with self._db.conexao() as conn:
            return repo.obter_por_call(conn, session_id, call_id)

    def pendentes(self, session_id: str) -> list[Confirmacao]:
        with self._db.conexao() as conn:
            return repo.listar_pendentes(conn, session_id)

    def responder(self, session_id: str, confirmacao_id: str, confirmado: bool) -> Confirmacao | None:
        """Retorna a confirmação respondida, ou None se não havia pendência com esse id nesta sessão."""
        with self._db.transacao() as conn:
            if not repo.responder_se_pendente(
                conn, confirmacao_id=confirmacao_id, session_id=session_id, aprovada=confirmado
            ):
                return None
            return repo.obter(conn, confirmacao_id)
