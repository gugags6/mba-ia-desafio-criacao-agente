"""Rotas do contrato da API do Residencial Aurora.

Conversa:     POST /sessoes · POST /sessoes/{id}/mensagens · POST /sessoes/{id}/confirmacoes
              GET  /sessoes/{id}/eventos
Verificação:  GET  /apartamentos/{n}/reservas · GET /apartamentos/{n}/visitantes
              (leem o banco direto, sem passar pelo modelo)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status

from app.api.schemas import (
    ConfirmacaoEntrada,
    ConfirmacaoPendente,
    CriarSessaoEntrada,
    Erro,
    MensagemEntrada,
    ReservaVerificacao,
    RespostaConversa,
    SessaoCriada,
    VisitanteVerificacao,
)
from app.assistente.conversa import (
    ConfirmacaoNaoPendente,
    RespostaConversa as RespostaDominio,
    ServicoConversa,
    SessaoNaoEncontrada,
)
from app.assistente.servicos import Servicos
from app.dominio.validacao import DadoInvalido

router = APIRouter()

_404 = {404: {"model": Erro, "description": "Sessão não encontrada."}}
_FALHA = {503: {"model": Erro, "description": "O modelo de linguagem está indisponível no momento."}}


def _conversa(request: Request) -> ServicoConversa:
    return request.app.state.conversa


def _servicos(request: Request) -> Servicos:
    return request.app.state.servicos


def _saida(r: RespostaDominio) -> RespostaConversa:
    return RespostaConversa(
        resposta=r.resposta,
        confirmacoes_pendentes=[
            ConfirmacaoPendente(id=c.id, acao=c.acao, detalhes=c.detalhes) for c in r.confirmacoes_pendentes
        ],
    )


def _sessao_inexistente() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "sessão não encontrada")


@router.post(
    "/sessoes",
    status_code=status.HTTP_201_CREATED,
    response_model=SessaoCriada,
    tags=["conversa"],
    summary="Criar sessão",
    responses={422: {"model": Erro, "description": "Apartamento inexistente."}},
)
async def criar_sessao(entrada: CriarSessaoEntrada, request: Request) -> SessaoCriada:
    """Cria uma conversa vinculada, de forma imutável, ao apartamento do morador autenticado."""
    try:
        session_id = await _conversa(request).criar_sessao(entrada.apartamento)
    except DadoInvalido as exc:
        raise HTTPException(422, str(exc)) from exc
    return SessaoCriada(session_id=session_id)


@router.post(
    "/sessoes/{session_id}/mensagens",
    response_model=RespostaConversa,
    tags=["conversa"],
    summary="Enviar mensagem",
    responses={**_404, **_FALHA},
)
async def enviar_mensagem(session_id: str, entrada: MensagemEntrada, request: Request) -> RespostaConversa:
    """Envia a mensagem ao assistente (Runner do ADK) e devolve a resposta e as confirmações pendentes."""
    try:
        return _saida(await _conversa(request).enviar_mensagem(session_id, entrada.texto))
    except SessaoNaoEncontrada as exc:
        raise _sessao_inexistente() from exc


@router.post(
    "/sessoes/{session_id}/confirmacoes",
    response_model=RespostaConversa,
    tags=["conversa"],
    summary="Responder confirmação",
    responses={
        **_404,
        409: {"model": Erro, "description": "Não existe confirmação pendente com esse id nesta sessão."},
        **_FALHA,
    },
)
async def responder_confirmacao(session_id: str, entrada: ConfirmacaoEntrada, request: Request) -> RespostaConversa:
    """Aprova (executa a ação uma única vez) ou nega (nada muda) uma confirmação pendente desta sessão."""
    try:
        return _saida(
            await _conversa(request).responder_confirmacao(session_id, entrada.id, entrada.confirmado)
        )
    except SessaoNaoEncontrada as exc:
        raise _sessao_inexistente() from exc
    except ConfirmacaoNaoPendente as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "não existe confirmação pendente com esse id nesta sessão"
        ) from exc


@router.get(
    "/sessoes/{session_id}/eventos",
    response_model=list[dict[str, Any]],
    tags=["conversa"],
    summary="Ver eventos da sessão",
    responses=_404,
)
async def eventos(session_id: str, request: Request) -> list[dict[str, Any]]:
    """Todos os eventos gravados na sessão, em ordem cronológica, com o conteúdo completo."""
    try:
        return await _conversa(request).eventos(session_id)
    except SessaoNaoEncontrada as exc:
        raise _sessao_inexistente() from exc


@router.get(
    "/apartamentos/{apartamento}/reservas",
    response_model=list[ReservaVerificacao],
    tags=["verificação"],
    summary="Reservas ativas do apartamento",
)
def reservas_do_apartamento(apartamento: str, request: Request) -> list[ReservaVerificacao]:
    """Lê o banco diretamente (sem modelo). Em produção ficaria atrás de acesso administrativo."""
    return [
        ReservaVerificacao(codigo=r.codigo, area=r.area, data=r.data)
        for r in _servicos(request).reservas.listar(apartamento)
    ]


@router.get(
    "/apartamentos/{apartamento}/visitantes",
    response_model=list[VisitanteVerificacao],
    tags=["verificação"],
    summary="Visitantes autorizados do apartamento",
)
def visitantes_do_apartamento(apartamento: str, request: Request) -> list[VisitanteVerificacao]:
    """Lê o banco diretamente (sem modelo). Em produção ficaria atrás de acesso administrativo."""
    return [
        VisitanteVerificacao(nome=v.nome, data=v.data) for v in _servicos(request).visitantes.listar(apartamento)
    ]
