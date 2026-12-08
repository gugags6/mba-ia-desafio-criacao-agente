"""Garantia 3 (+2): sessões de conversa persistentes e vinculadas a um apartamento.

A sessão do ADK (eventos e state) vive no SqliteSessionService; o vínculo
sessão -> apartamento vive no banco de domínio (tabela `sessoes`, imutável).
Retomar uma conversa é só buscar pelo mesmo session_id: nada fica em memória.
"""

from __future__ import annotations

from google.adk.sessions.base_session_service import BaseSessionService
from google.adk.sessions.session import Session

from app.dominio.catalogo import CatalogoService
from app.dominio.sessoes import SessoesService
from app.dominio.validacao import DadoInvalido

CHAVE_APARTAMENTO = "apartamento"


class GerenciadorSessoes:
    def __init__(
        self,
        session_service: BaseSessionService,
        sessoes: SessoesService,
        catalogo: CatalogoService,
        app_name: str,
    ) -> None:
        self._session_service = session_service
        self._sessoes = sessoes
        self._catalogo = catalogo
        self.app_name = app_name

    async def criar(self, apartamento: str) -> str:
        """Cria a sessão do ADK e grava o vínculo com o apartamento (uma única vez)."""
        apartamento = str(apartamento).strip()
        if not self._catalogo.apartamento_existe(apartamento):
            raise DadoInvalido(f"apartamento inexistente: {apartamento!r}")
        sessao = await self._session_service.create_session(
            app_name=self.app_name,
            user_id=apartamento,
            state={CHAVE_APARTAMENTO: apartamento},
        )
        try:
            self._sessoes.vincular(sessao.id, apartamento)
        except BaseException:
            await self._session_service.delete_session(
                app_name=self.app_name, user_id=apartamento, session_id=sessao.id
            )
            raise
        return sessao.id

    def apartamento(self, session_id: str) -> str | None:
        if not self._sessoes.existe(session_id):
            return None
        return self._sessoes.apartamento_da_sessao(session_id)

    async def obter(self, session_id: str) -> Session | None:
        """Sessão completa (com todos os eventos), ou None se não existe."""
        apartamento = self.apartamento(session_id)
        if apartamento is None:
            return None
        return await self._session_service.get_session(
            app_name=self.app_name, user_id=apartamento, session_id=session_id
        )
