"""Validações de entrada compartilhadas pelos serviços."""

from __future__ import annotations

import re
from datetime import date

_DATA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DadoInvalido(ValueError):
    """Entrada que não respeita o formato ou não existe no catálogo."""


def validar_data(valor: str) -> str:
    """Exige AAAA-MM-DD e uma data de calendário real."""
    valor = (valor or "").strip()
    if not _DATA_RE.match(valor):
        raise DadoInvalido(f"data inválida: {valor!r} (use AAAA-MM-DD)")
    try:
        date.fromisoformat(valor)
    except ValueError as exc:
        raise DadoInvalido(f"data inexistente: {valor!r}") from exc
    return valor


def normalizar_nome(valor: str) -> str:
    nome = " ".join((valor or "").split())
    if not nome:
        raise DadoInvalido("nome do visitante vazio")
    return nome
