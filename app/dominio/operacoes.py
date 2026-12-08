"""Casos de uso do morador, chamados pelas tools.

Regras transversais:
- Garantia 2: todo método recebe um `ContextoMorador` (resolvido a partir da
  sessão). Nenhum método aceita número de apartamento.
- Garantia 1: ações confirmáveis passam por `decisao_da_chamada` (estado no banco).
- Garantia 5: a gravação da reserva é protegida pelo índice único; perder a
  disputa devolve `indisponivel`.
- Recusas de negócio e entradas inválidas viram resultados (`status`), nunca
  exceções: nada aqui deve se transformar em HTTP 500.
- Os resultados nunca contêm dados de outros apartamentos.
"""

from __future__ import annotations

from typing import Any

from app.dominio.catalogo import CatalogoService
from app.dominio.confirmacao import (
    ACAO_AUTORIZAR_VISITANTE,
    ACAO_RESERVAR_AREA,
    Decisao,
    autorizacao_exige_confirmacao,
    decisao_da_chamada,
    reserva_exige_confirmacao,
)
from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.contexto import ContextoMorador
from app.dominio.reservas import ReservasService
from app.dominio.validacao import DadoInvalido, normalizar_nome, validar_data
from app.dominio.visitantes import VisitantesService
from app.persistencia.db import Database
from app.persistencia.modelos import Reserva

Resultado = dict[str, Any]


def _portao_de_execucao(decisao: Decisao, confirmacao_runtime: bool | None) -> Decisao:
    """Garantia 1: uma ação confirmável só executa com as duas aprovações.

    - `decisao` vem do BANCO: a rota de confirmações gravou `aprovada` para esta
      sessão e esta chamada (UPDATE atômico; só uma resposta por pendência).
    - `confirmacao_runtime` vem do ADK: é a `ToolConfirmation` que o Runner entrega à
      tool quando retoma a chamada original (None = a tool não está sendo retomada).
      Não é argumento de tool; o modelo não consegue defini-la.

    Banco aprovado sem retomada do Runner -> continua aguardando (nada executa fora
    do fluxo do ADK). Runtime negado -> rejeitada, seja qual for o banco.
    """
    if confirmacao_runtime is False:
        return Decisao.REJEITADA
    if decisao is Decisao.APROVADA and confirmacao_runtime is not True:
        return Decisao.PENDENTE
    return decisao


def _invalido(exc: DadoInvalido) -> Resultado:
    return {"status": "dado_invalido", "mensagem": str(exc)}


class OperacoesMorador:
    def __init__(self, db: Database) -> None:
        self._catalogo = CatalogoService(db)
        self._reservas = ReservasService(db)
        self._visitantes = VisitantesService(db)
        self._confirmacoes = ConfirmacoesService(db)

    # --- apoio ----------------------------------------------------------------

    def _reserva_publica(self, r: Reserva) -> Resultado:
        """Reserva do PRÓPRIO apartamento, no formato exposto à conversa."""
        return {
            "codigo": r.codigo,
            "area": r.area,
            "area_nome": self._catalogo.area(r.area).nome,
            "data": r.data,
        }

    def areas(self) -> list[Resultado]:
        return [
            {"id": a.id, "nome": a.nome, "taxa": a.taxa, "exige_confirmacao": reserva_exige_confirmacao(a)}
            for a in self._catalogo.areas()
        ]

    # --- reservas ---------------------------------------------------------------

    def minhas_reservas(self, ctx: ContextoMorador) -> Resultado:
        return {"reservas": [self._reserva_publica(r) for r in self._reservas.listar(ctx.apartamento)]}

    def disponibilidade(self, ctx: ContextoMorador, area_id: str, data: str) -> Resultado:
        """Só livre/ocupado: nunca código, apartamento ou morador da reserva existente."""
        try:
            area = self._catalogo.area(area_id)
            data = validar_data(data)
            return {"area": area.id, "data": data, "disponivel": self._reservas.data_disponivel(area.id, data)}
        except DadoInvalido as exc:
            return _invalido(exc)

    def solicitar_reserva(
        self,
        ctx: ContextoMorador,
        area_id: str,
        data: str,
        *,
        call_id: str | None,
        confirmacao_runtime: bool | None = None,
    ) -> Resultado:
        """Reserva uma área para o apartamento da sessão.

        Sem taxa: grava direto. Com taxa: na primeira chamada devolve
        `requer_confirmacao` (com os detalhes) e não grava nada. Só grava quando as
        DUAS condições valem (ver `_portao_de_execucao`).
        """
        try:
            area = self._catalogo.area(area_id)
            data = validar_data(data)
        except DadoInvalido as exc:
            return _invalido(exc)
        detalhes = {"area": area.id, "area_nome": area.nome, "data": data, "taxa": area.taxa}

        if reserva_exige_confirmacao(area):
            decisao = decisao_da_chamada(
                self._confirmacoes, ctx, call_id, {"area": area.id, "data": data}
            )
            decisao = _portao_de_execucao(decisao, confirmacao_runtime)
            if decisao is Decisao.REJEITADA:
                return {"status": "rejeitada", "detalhes": detalhes}
            if decisao is Decisao.PENDENTE:
                return {"status": "aguardando_confirmacao", "acao": ACAO_RESERVAR_AREA, "detalhes": detalhes}
            if decisao is Decisao.SEM_PEDIDO:
                # Data já ocupada: recusa logo, sem pedir confirmação (e sem dizer de quem é).
                if not self._reservas.data_disponivel(area.id, data):
                    return {"status": "indisponivel", "detalhes": detalhes}
                return {"status": "requer_confirmacao", "acao": ACAO_RESERVAR_AREA, "detalhes": detalhes}
            # Decisao.APROVADA: segue para a gravação.

        resultado = self._reservas.criar(ctx.apartamento, area.id, data, origem=call_id)
        if resultado.status == "indisponivel":
            return {"status": "indisponivel", "detalhes": detalhes}
        return {
            "status": "reservada",
            "gera_cobranca": area.gera_cobranca,
            "reserva": self._reserva_publica(resultado.reserva),
        }

    def cancelar_reserva(
        self,
        ctx: ContextoMorador,
        *,
        codigo: str | None = None,
        area_id: str | None = None,
        data: str | None = None,
    ) -> Resultado:
        """Regra 4: cancela reserva do próprio apartamento, sem confirmação."""
        try:
            r = self._reservas.cancelar(ctx.apartamento, codigo=codigo, area_id=area_id, data=data)
        except DadoInvalido as exc:
            return _invalido(exc)
        if r.status == "cancelada":
            return {"status": "cancelada", "reserva": self._reserva_publica(r.reserva)}
        if r.status == "ambigua":
            return {
                "status": "ambigua",
                "mensagem": "Mais de uma reserva sua corresponde; informe o código ou a data.",
                "candidatas": [self._reserva_publica(c) for c in r.candidatas],
            }
        return {
            "status": "nao_encontrada",
            "mensagem": "Nenhuma reserva ativa do seu apartamento corresponde ao pedido.",
        }

    # --- visitantes -------------------------------------------------------------

    def meus_visitantes(self, ctx: ContextoMorador) -> Resultado:
        return {
            "visitantes": [{"nome": v.nome, "data": v.data} for v in self._visitantes.listar(ctx.apartamento)]
        }

    def solicitar_autorizacao_visitante(
        self,
        ctx: ContextoMorador,
        nome: str,
        data: str,
        *,
        call_id: str | None,
        confirmacao_runtime: bool | None = None,
    ) -> Resultado:
        """Autoriza a entrada de um visitante: sempre exige confirmação aprovada."""
        try:
            nome = normalizar_nome(nome)
            data = validar_data(data)
        except DadoInvalido as exc:
            return _invalido(exc)
        detalhes = {"nome": nome, "data": data}

        if autorizacao_exige_confirmacao():
            decisao = decisao_da_chamada(self._confirmacoes, ctx, call_id, detalhes)
            decisao = _portao_de_execucao(decisao, confirmacao_runtime)
            if decisao is Decisao.REJEITADA:
                return {"status": "rejeitada", "detalhes": detalhes}
            if decisao is Decisao.PENDENTE:
                return {"status": "aguardando_confirmacao", "acao": ACAO_AUTORIZAR_VISITANTE, "detalhes": detalhes}
            if decisao is Decisao.SEM_PEDIDO:
                return {"status": "requer_confirmacao", "acao": ACAO_AUTORIZAR_VISITANTE, "detalhes": detalhes}

        r = self._visitantes.autorizar(ctx.apartamento, nome, data, origem=call_id)
        return {"status": "autorizado", "visitante": {"nome": r.visitante.nome, "data": r.visitante.data}}
