"""Garantia 1: política de confirmação e portão de execução.

- Quais ações exigem confirmação é decidido aqui, em código (regras 2 e 3):
  reservar área com taxa > 0 e autorizar visitante (sempre).
- Uma ação confirmável só executa quando o BANCO tem uma confirmação `aprovada`
  para esta sessão e esta chamada de tool (`call_id`). Nada que o modelo escreva
  ou passe como argumento altera esse estado: ele só muda pela rota de
  confirmações (`ConfirmacoesService.responder`, UPDATE condicional atômico).
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.contexto import ContextoMorador
from app.persistencia.modelos import Area

ACAO_RESERVAR_AREA = "reservar_area"
ACAO_AUTORIZAR_VISITANTE = "autorizar_visitante"


def reserva_exige_confirmacao(area: Area) -> bool:
    """Regra 2: reservar área com taxa maior que zero gera cobrança."""
    return area.gera_cobranca


def autorizacao_exige_confirmacao() -> bool:
    """Regra 3: autorizar visitante libera acesso ao prédio, sempre."""
    return True


class Decisao(Enum):
    SEM_PEDIDO = "sem_pedido"  # nenhuma confirmação registrada para esta chamada
    PENDENTE = "pendente"
    APROVADA = "aprovada"
    REJEITADA = "rejeitada"


def decisao_da_chamada(
    confirmacoes: ConfirmacoesService,
    ctx: ContextoMorador,
    call_id: str | None,
    detalhes_esperados: dict[str, Any],
) -> Decisao:
    """Estado da confirmação desta chamada, nesta sessão.

    Uma confirmação de outra sessão nunca é encontrada (filtro por session_id).
    Se os detalhes aprovados divergem dos argumentos atuais, nada é autorizado.
    """
    if not call_id:
        return Decisao.SEM_PEDIDO
    confirmacao = confirmacoes.da_chamada(ctx.session_id, call_id)
    if confirmacao is None:
        return Decisao.SEM_PEDIDO
    if any(confirmacao.detalhes.get(k) != v for k, v in detalhes_esperados.items()):
        return Decisao.REJEITADA
    return Decisao(confirmacao.status)
