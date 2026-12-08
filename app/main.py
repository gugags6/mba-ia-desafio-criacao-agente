"""Aplicação FastAPI e comando de subida (`uv run aurora-api`)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app import config
from app.api.rotas import router
from app.assistente.app_runner import Assistente, criar_assistente
from app.assistente.conversa import FalhaNoAssistente, ServicoConversa
from app.persistencia.carga_inicial import inicializar
from app.persistencia.db import Database

logger = logging.getLogger(__name__)

DESCRICAO = """
API do assistente virtual do Residencial Aurora (Google ADK + Gemini).

- **Conversa**: o morador conversa por sessão; o apartamento é fixado na criação da sessão.
- **Confirmações**: ações que geram cobrança ou liberam acesso ficam pendentes até a rota de confirmações.
- **Verificação**: rotas que leem os dados do condomínio diretamente, sem passar pelo modelo.
"""


def _assistente_padrao() -> Assistente:
    db = Database(config.DOMINIO_DB_PATH)
    # Cria o schema e, só se o banco for novo, carrega dados/*.json. Nunca apaga nada.
    inicializar(db, config.DADOS_DIR)
    return criar_assistente(db, config.SESSOES_DB_PATH)


def criar_app(construir_assistente: Callable[[], Assistente] = _assistente_padrao) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        assistente = construir_assistente()
        app.state.assistente = assistente
        app.state.servicos = assistente.servicos
        app.state.conversa = ServicoConversa(assistente)
        try:
            yield
        finally:
            await assistente.fechar()

    app = FastAPI(
        title="Residencial Aurora - Assistente",
        version="1.0.0",
        description=DESCRICAO,
        lifespan=lifespan,
    )
    app.include_router(router)

    @app.exception_handler(FalhaNoAssistente)
    async def _falha_no_assistente(request: Request, exc: FalhaNoAssistente) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "o assistente está indisponível no momento; tente novamente"},
        )

    return app


app = criar_app()


def run() -> None:
    uvicorn.run("app.main:app", host="0.0.0.0", port=config.PORT)
