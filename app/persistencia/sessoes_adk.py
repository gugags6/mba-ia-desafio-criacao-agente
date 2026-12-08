"""Serviço de sessões persistente do Google ADK (eventos e state em SQLite)."""

from __future__ import annotations

from pathlib import Path

from google.adk.sessions.sqlite_session_service import SqliteSessionService


def criar_session_service(path: Path) -> SqliteSessionService:
    """SqliteSessionService nativo do ADK 2 (aiosqlite), num arquivo separado do domínio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSessionService(str(path))
