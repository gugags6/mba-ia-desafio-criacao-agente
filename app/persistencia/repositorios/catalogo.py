"""Repositório do catálogo: apartamentos e áreas comuns."""

from __future__ import annotations

import sqlite3

from app.persistencia.modelos import Apartamento, Area


def substituir_apartamentos(conn: sqlite3.Connection, apartamentos: list[Apartamento]) -> None:
    conn.executemany(
        "INSERT INTO apartamentos (numero, morador) VALUES (?, ?) "
        "ON CONFLICT (numero) DO UPDATE SET morador = excluded.morador",
        [(a.numero, a.morador) for a in apartamentos],
    )


def substituir_areas(conn: sqlite3.Connection, areas: list[Area]) -> None:
    conn.executemany(
        "INSERT INTO areas (id, nome, taxa) VALUES (?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET nome = excluded.nome, taxa = excluded.taxa",
        [(a.id, a.nome, float(a.taxa)) for a in areas],
    )


def listar_apartamentos(conn: sqlite3.Connection) -> list[Apartamento]:
    rows = conn.execute("SELECT numero, morador FROM apartamentos ORDER BY numero").fetchall()
    return [Apartamento(r["numero"], r["morador"]) for r in rows]


def obter_apartamento(conn: sqlite3.Connection, numero: str) -> Apartamento | None:
    r = conn.execute("SELECT numero, morador FROM apartamentos WHERE numero = ?", (numero,)).fetchone()
    return Apartamento(r["numero"], r["morador"]) if r else None


def listar_areas(conn: sqlite3.Connection) -> list[Area]:
    rows = conn.execute("SELECT id, nome, taxa FROM areas ORDER BY id").fetchall()
    return [Area(r["id"], r["nome"], r["taxa"]) for r in rows]


def obter_area(conn: sqlite3.Connection, area_id: str) -> Area | None:
    r = conn.execute("SELECT id, nome, taxa FROM areas WHERE id = ?", (area_id,)).fetchone()
    return Area(r["id"], r["nome"], r["taxa"]) if r else None
