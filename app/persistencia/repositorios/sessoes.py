"""Repositório do vínculo sessão -> apartamento."""

from __future__ import annotations

import sqlite3

from app.persistencia.modelos import Sessao


def inserir(conn: sqlite3.Connection, session_id: str, apartamento: str) -> None:
    """Levanta IntegrityError se a sessão já existe ou o apartamento não existe."""
    conn.execute(
        "INSERT INTO sessoes (session_id, apartamento) VALUES (?, ?)", (session_id, apartamento)
    )


def obter(conn: sqlite3.Connection, session_id: str) -> Sessao | None:
    r = conn.execute(
        "SELECT session_id, apartamento, criada_em FROM sessoes WHERE session_id = ?", (session_id,)
    ).fetchone()
    return Sessao(r["session_id"], r["apartamento"], r["criada_em"]) if r else None


def apagar_todas(conn: sqlite3.Connection) -> None:
    """Usado só pela restauração (confirmações caem junto via ON DELETE CASCADE)."""
    conn.execute("DELETE FROM sessoes")
