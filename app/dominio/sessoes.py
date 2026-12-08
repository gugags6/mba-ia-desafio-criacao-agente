"""Serviço do vínculo sessão -> apartamento (Garantia 2).

O apartamento é gravado uma única vez, na criação da sessão; um trigger no banco
impede qualquer alteração posterior. As tools leem o apartamento daqui.
"""

from __future__ import annotations

from app.dominio.validacao import DadoInvalido
from app.persistencia.db import Database
from app.persistencia.repositorios import catalogo as catalogo_repo
from app.persistencia.repositorios import sessoes as repo


class SessaoInexistente(LookupError):
    pass


class SessoesService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def vincular(self, session_id: str, apartamento: str) -> None:
        apartamento = str(apartamento).strip()
        with self._db.transacao() as conn:
            if catalogo_repo.obter_apartamento(conn, apartamento) is None:
                raise DadoInvalido(f"apartamento inexistente: {apartamento!r}")
            repo.inserir(conn, session_id, apartamento)

    def existe(self, session_id: str) -> bool:
        with self._db.conexao() as conn:
            return repo.obter(conn, session_id) is not None

    def apartamento_da_sessao(self, session_id: str) -> str:
        with self._db.conexao() as conn:
            sessao = repo.obter(conn, session_id)
        if sessao is None:
            raise SessaoInexistente(session_id)
        return sessao.apartamento
