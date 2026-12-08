"""Repositório de reservas e do histórico de códigos."""

from __future__ import annotations

import sqlite3

from app.persistencia.modelos import Reserva

_COLUNAS = "codigo, apartamento, area, data, status, origem, criada_em, cancelada_em"


def codigo_ja_emitido(conn: sqlite3.Connection, codigo: str) -> bool:
    return conn.execute("SELECT 1 FROM codigos_reserva WHERE codigo = ?", (codigo,)).fetchone() is not None


def registrar_codigo(conn: sqlite3.Connection, codigo: str) -> None:
    """Grava o código no histórico. Levanta IntegrityError se ele já foi emitido."""
    conn.execute("INSERT INTO codigos_reserva (codigo) VALUES (?)", (codigo,))


def registrar_codigo_se_novo(conn: sqlite3.Connection, codigo: str) -> None:
    conn.execute("INSERT OR IGNORE INTO codigos_reserva (codigo) VALUES (?)", (codigo,))


def inserir(
    conn: sqlite3.Connection,
    *,
    codigo: str,
    apartamento: str,
    area: str,
    data: str,
    origem: str | None = None,
) -> None:
    """Insere uma reserva ativa.

    Levanta sqlite3.IntegrityError se já existe reserva ativa para (area, data)
    (índice ux_reservas_area_data_ativa), se o código/origem se repete ou se
    apartamento/área não existem.
    """
    conn.execute(
        "INSERT INTO reservas (codigo, apartamento, area, data, origem) VALUES (?, ?, ?, ?, ?)",
        (codigo, apartamento, area, data, origem),
    )


def obter(conn: sqlite3.Connection, codigo: str) -> Reserva | None:
    r = conn.execute(f"SELECT {_COLUNAS} FROM reservas WHERE codigo = ?", (codigo,)).fetchone()
    return Reserva.de_linha(r) if r else None


def obter_por_origem(conn: sqlite3.Connection, origem: str) -> Reserva | None:
    r = conn.execute(f"SELECT {_COLUNAS} FROM reservas WHERE origem = ?", (origem,)).fetchone()
    return Reserva.de_linha(r) if r else None


def listar_ativas_do_apartamento(conn: sqlite3.Connection, apartamento: str) -> list[Reserva]:
    rows = conn.execute(
        f"SELECT {_COLUNAS} FROM reservas WHERE apartamento = ? AND status = 'ativa' "
        "ORDER BY data, area",
        (apartamento,),
    ).fetchall()
    return [Reserva.de_linha(r) for r in rows]


def buscar_ativas_do_apartamento(
    conn: sqlite3.Connection,
    apartamento: str,
    *,
    codigo: str | None = None,
    area: str | None = None,
    data: str | None = None,
) -> list[Reserva]:
    """Reservas ativas DO apartamento informado que casam com os filtros dados."""
    sql = f"SELECT {_COLUNAS} FROM reservas WHERE apartamento = ? AND status = 'ativa'"
    params: list[str] = [apartamento]
    for coluna, valor in (("codigo", codigo), ("area", area), ("data", data)):
        if valor is not None:
            sql += f" AND {coluna} = ?"
            params.append(valor)
    rows = conn.execute(sql + " ORDER BY data, area", params).fetchall()
    return [Reserva.de_linha(r) for r in rows]


def existe_ativa(conn: sqlite3.Connection, area: str, data: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND status = 'ativa'", (area, data)
        ).fetchone()
        is not None
    )


def cancelar(conn: sqlite3.Connection, codigo: str, apartamento: str) -> bool:
    """Cancela a reserva se ela é ativa e pertence ao apartamento. Retorna se cancelou."""
    cur = conn.execute(
        "UPDATE reservas SET status = 'cancelada', "
        "cancelada_em = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
        "WHERE codigo = ? AND apartamento = ? AND status = 'ativa'",
        (codigo, apartamento),
    )
    return cur.rowcount == 1


def apagar_todas(conn: sqlite3.Connection) -> None:
    """Usado só pela restauração. O histórico de códigos é preservado."""
    conn.execute("DELETE FROM reservas")
