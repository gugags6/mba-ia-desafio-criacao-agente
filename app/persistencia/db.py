"""Conexão SQLite, PRAGMAs de concorrência e controle de transações.

Cada operação abre a própria conexão (barata no SQLite), o que permite uso
seguro a partir de várias threads/requisições simultâneas. As escritas usam
`BEGIN IMMEDIATE`: o lock de escrita é obtido no início da transação, e outra
escrita concorrente espera (busy_timeout) em vez de falhar no meio.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

BUSY_TIMEOUT_MS = 10_000


class Database:
    """Ponto de acesso ao banco de domínio (um arquivo SQLite)."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def _conectar(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: autocommit; as transações são abertas explicitamente.
        conn = sqlite3.connect(
            self.path,
            timeout=BUSY_TIMEOUT_MS / 1000,
            isolation_level=None,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def conexao(self) -> Iterator[sqlite3.Connection]:
        """Conexão para leituras (cada SELECT já é atômico)."""
        conn = self._conectar()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transacao(self) -> Iterator[sqlite3.Connection]:
        """Transação de escrita: BEGIN IMMEDIATE, COMMIT no sucesso, ROLLBACK em erro."""
        conn = self._conectar()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    def criar_schema(self) -> None:
        """Cria tabelas, índices e triggers (idempotente) e liga o modo WAL."""
        conn = self._conectar()
        try:
            # WAL: leitores não bloqueiam o escritor e vice-versa. É persistente no arquivo.
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        finally:
            conn.close()
