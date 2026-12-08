"""Garantia 2: contexto autenticado do morador.

Toda operação de negócio recebe um `ContextoMorador`, nunca um número de
apartamento solto. O contexto só é construído a partir do `session_id` (que vem
do runtime do ADK, não do modelo), consultando o vínculo gravado uma única vez
na criação da sessão (tabela `sessoes`, protegida por trigger contra alteração).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.dominio.sessoes import SessoesService


class ContextoInvalido(PermissionError):
    """Sessão desconhecida ou divergência entre o state da sessão e o vínculo gravado."""


@dataclass(frozen=True)
class ContextoMorador:
    session_id: str
    apartamento: str


def resolver_contexto(
    sessoes: SessoesService, session_id: str | None, apartamento_no_state: str | None = None
) -> ContextoMorador:
    """Monta o contexto a partir da sessão.

    `apartamento_no_state` (cópia guardada no state da sessão do ADK) é apenas
    conferido: se divergir do vínculo do banco, a operação é recusada. A fonte da
    verdade é sempre o banco.
    """
    if not session_id:
        raise ContextoInvalido("operação sem sessão")
    if not sessoes.existe(session_id):
        raise ContextoInvalido("sessão desconhecida")
    apartamento = sessoes.apartamento_da_sessao(session_id)
    if apartamento_no_state is not None and str(apartamento_no_state) != apartamento:
        raise ContextoInvalido("apartamento da sessão divergente")
    return ContextoMorador(session_id=session_id, apartamento=apartamento)
