"""Serviço de catálogo: apartamentos e áreas comuns (carregados de dados/)."""

from __future__ import annotations

import re
import unicodedata

from app.dominio.validacao import DadoInvalido
from app.persistencia.db import Database
from app.persistencia.modelos import Area
from app.persistencia.repositorios import catalogo as repo


def _chave(texto: str | None) -> str:
    """Normaliza para comparação: sem acentos, minúsculas, só letras/dígitos separados por '-'."""
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in sem_acento if not unicodedata.combining(c)).lower()
    return "-".join(re.findall(r"[a-z0-9]+", sem_acento))


class CatalogoService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def areas(self) -> list[Area]:
        with self._db.conexao() as conn:
            return repo.listar_areas(conn)

    def area(self, area_id: str) -> Area:
        """Área pelo id ("salao-de-festas") ou pelo nome ("Salão de festas"), sem acento/caixa."""
        chave = _chave(area_id)
        with self._db.conexao() as conn:
            area = repo.obter_area(conn, (area_id or "").strip())
            if area is None:
                area = next(
                    (a for a in repo.listar_areas(conn) if chave in (_chave(a.id), _chave(a.nome))),
                    None,
                )
        if area is None:
            raise DadoInvalido(f"área inexistente: {area_id!r}")
        return area

    def apartamento_existe(self, numero: str) -> bool:
        with self._db.conexao() as conn:
            return repo.obter_apartamento(conn, str(numero)) is not None
