"""Repositório de confirmações (pendentes, aprovadas e rejeitadas)."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from app.persistencia.modelos import Confirmacao

_COLUNAS = (
    "id, session_id, acao, detalhes, call_id, invocation_id, status, criada_em, respondida_em"
)


def inserir(
    conn: sqlite3.Connection,
    *,
    id: str,
    session_id: str,
    acao: str,
    detalhes: dict[str, Any],
    call_id: str | None = None,
    invocation_id: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO confirmacoes (id, session_id, acao, detalhes, call_id, invocation_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (id, session_id, acao, json.dumps(detalhes, ensure_ascii=False), call_id, invocation_id),
    )


def obter(conn: sqlite3.Connection, confirmacao_id: str) -> Confirmacao | None:
    r = conn.execute(f"SELECT {_COLUNAS} FROM confirmacoes WHERE id = ?", (confirmacao_id,)).fetchone()
    return Confirmacao.de_linha(r) if r else None


def obter_por_call(conn: sqlite3.Connection, session_id: str, call_id: str) -> Confirmacao | None:
    """Confirmação pedida pela chamada de tool `call_id` NESTA sessão."""
    r = conn.execute(
        f"SELECT {_COLUNAS} FROM confirmacoes WHERE session_id = ? AND call_id = ?",
        (session_id, call_id),
    ).fetchone()
    return Confirmacao.de_linha(r) if r else None


def listar_pendentes(conn: sqlite3.Connection, session_id: str) -> list[Confirmacao]:
    rows = conn.execute(
        f"SELECT {_COLUNAS} FROM confirmacoes WHERE session_id = ? AND status = 'pendente' "
        "ORDER BY criada_em, rowid",
        (session_id,),
    ).fetchall()
    return [Confirmacao.de_linha(r) for r in rows]


def responder_se_pendente(
    conn: sqlite3.Connection, *, confirmacao_id: str, session_id: str, aprovada: bool
) -> bool:
    """Marca a resposta de forma atômica.

    Só altera a linha se ela existe, é desta sessão e ainda está pendente.
    Retorna False em qualquer outro caso (id inexistente, de outra sessão ou já respondido).
    """
    cur = conn.execute(
        "UPDATE confirmacoes SET status = ?, respondida_em = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
        "WHERE id = ? AND session_id = ? AND status = 'pendente'",
        ("aprovada" if aprovada else "rejeitada", confirmacao_id, session_id),
    )
    return cur.rowcount == 1
