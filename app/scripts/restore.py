"""Restaura reservas e visitantes ao estado de dados/ (`uv run aurora-restore`).

Também apaga sessões (ADK) e confirmações. Os arquivos de dados/ só são lidos.
Execute com a API parada.
"""

import socket

from app import config
from app.persistencia.carga_inicial import restaurar
from app.persistencia.db import Database


def api_em_execucao(porta: int = config.PORT) -> bool:
    """True se há algo escutando na porta da API (localhost)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def main() -> None:
    if api_em_execucao():
        raise SystemExit(
            f"A API parece estar rodando na porta {config.PORT}. Pare a API antes de restaurar "
            "(a restauração apaga o banco de sessões em uso)."
        )
    restaurar(Database(config.DOMINIO_DB_PATH), config.DADOS_DIR, config.SESSOES_DB_PATH)
    print(f"Dados restaurados a partir de {config.DADOS_DIR} em {config.DOMINIO_DB_PATH}.")
    print(f"Sessões apagadas ({config.SESSOES_DB_PATH}).")


if __name__ == "__main__":
    main()
