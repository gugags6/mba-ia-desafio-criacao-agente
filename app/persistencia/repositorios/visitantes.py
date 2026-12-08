"""Repositório de visitantes autorizados."""

from __future__ import annotations

import sqlite3

from app.persistencia.modelos import Visitante

_COLUNAS = "id, apartamento, nome, data, origem, criado_em"


def inserir(
    conn: sqlite3.Connection, *, apartamento: str, nome: str, data: str, origem: str | None = None
) -> int:
    """Insere a autorização. Levanta IntegrityError se (apartamento, nome, data) ou origem repetem."""
    cur = conn.execute(
        "INSERT INTO visitantes (apartamento, nome, data, origem) VALUES (?, ?, ?, ?)",
        (apartamento, nome, data, origem),
    )
    return int(cur.lastrowid)


def obter(conn: sqlite3.Connection, visitante_id: int) -> Visitante | None:
    r = conn.execute(f"SELECT {_COLUNAS} FROM visitantes WHERE id = ?", (visitante_id,)).fetchone()
    return Visitante.de_linha(r) if r else None


def obter_por_origem(conn: sqlite3.Connection, origem: str) -> Visitante | None:
    r = conn.execute(f"SELECT {_COLUNAS} FROM visitantes WHERE origem = ?", (origem,)).fetchone()
    return Visitante.de_linha(r) if r else None


def obter_por_chave(conn: sqlite3.Connection, apartamento: str, nome: str, data: str) -> Visitante | None:
    r = conn.execute(
        f"SELECT {_COLUNAS} FROM visitantes WHERE apartamento = ? AND nome = ? AND data = ?",
        (apartamento, nome, data),
    ).fetchone()
    return Visitante.de_linha(r) if r else None


def listar_do_apartamento(conn: sqlite3.Connection, apartamento: str) -> list[Visitante]:
    rows = conn.execute(
        f"SELECT {_COLUNAS} FROM visitantes WHERE apartamento = ? ORDER BY data, nome",
        (apartamento,),
    ).fetchall()
    return [Visitante.de_linha(r) for r in rows]


def apagar_todos(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM visitantes")
