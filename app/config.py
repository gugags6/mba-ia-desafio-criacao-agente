"""Configuração carregada do ambiente (.env)."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")
# Variáveis vazias de modo Vertex/Enterprise só geram avisos de depreciação no SDK;
# vazias, o padrão já é a API do Gemini (AI Studio) com GOOGLE_API_KEY.
for _var in ("GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_ENTERPRISE"):
    if os.environ.get(_var) == "":
        os.environ.pop(_var)

DADOS_DIR = ROOT_DIR / "dados"  # estado inicial, somente leitura
DATA_DIR = Path(os.getenv("AURORA_DATA_DIR") or ROOT_DIR / "data")
DOMINIO_DB_PATH = DATA_DIR / "aurora.db"
SESSOES_DB_PATH = DATA_DIR / "sessions.db"

APP_NAME = "residencial_aurora"  # nome do App do ADK (chave das sessões)

GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash"
PORT = int(os.getenv("AURORA_PORT") or 8000)
