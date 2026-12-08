"""Montagem do App, do Runner e do serviço de sessões persistente.

Um único Runner por processo, criado na subida da API. Sessões e eventos ficam no
SqliteSessionService (data/sessions.db); nada de conversa fica em memória, então
reiniciar o processo e montar tudo de novo retoma as mesmas sessões.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from google.adk.agents.llm_agent import LlmAgent
from google.adk.apps.app import App
from google.adk.runners import Runner
from google.adk.sessions.sqlite_session_service import SqliteSessionService

from app import config
from app.assistente.agentes import Modelo, criar_residencial_aurora_agent
from app.assistente.servicos import Servicos
from app.assistente.sessoes import GerenciadorSessoes
from app.dominio.catalogo import CatalogoService
from app.persistencia.db import Database
from app.persistencia.sessoes_adk import criar_session_service


@dataclass
class Assistente:
    db: Database
    servicos: Servicos
    agente: LlmAgent
    app: App
    session_service: SqliteSessionService
    runner: Runner
    sessoes: GerenciadorSessoes

    async def fechar(self) -> None:
        await self.runner.close()
        await self.session_service.close()


def criar_assistente(
    db: Database,
    sessoes_db_path: Path = config.SESSOES_DB_PATH,
    modelo: Modelo | None = None,
) -> Assistente:
    servicos = Servicos.de_banco(db)
    agente = criar_residencial_aurora_agent(servicos, modelo)
    # Sem resumability_config: a resposta de confirmação chega como FunctionResponse
    # do usuário e o Runner a roteia ao agente que emitiu o pedido (ROUTE_TO_AUTHOR).
    app = App(name=config.APP_NAME, root_agent=agente)
    session_service = criar_session_service(sessoes_db_path)
    runner = Runner(app=app, session_service=session_service)
    gerenciador = GerenciadorSessoes(session_service, servicos.sessoes, CatalogoService(db), config.APP_NAME)
    return Assistente(db, servicos, agente, app, session_service, runner, gerenciador)
