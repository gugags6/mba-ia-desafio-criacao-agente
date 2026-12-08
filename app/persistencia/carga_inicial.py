"""Carga do estado inicial a partir de dados/*.json e restauração.

Os arquivos de dados/ são abertos apenas para leitura; nada aqui escreve neles.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.persistencia.db import Database
from app.persistencia.modelos import Apartamento, Area
from app.persistencia.repositorios import catalogo as catalogo_repo
from app.persistencia.repositorios import reservas as reservas_repo
from app.persistencia.repositorios import sessoes as sessoes_repo
from app.persistencia.repositorios import visitantes as visitantes_repo

# PRAGMA user_version marca que o banco já recebeu o estado inicial.
_VERSAO_CARREGADO = 1


@dataclass(frozen=True)
class DadosIniciais:
    apartamentos: list[Apartamento]
    areas: list[Area]
    reservas: list[dict]
    visitantes: list[dict]


def _ler_json(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def ler_dados_iniciais(dados_dir: Path) -> DadosIniciais:
    return DadosIniciais(
        apartamentos=[
            Apartamento(str(a["numero"]), a["morador"])
            for a in _ler_json(dados_dir / "apartamentos.json")
        ],
        areas=[Area(a["id"], a["nome"], float(a["taxa"])) for a in _ler_json(dados_dir / "areas.json")],
        reservas=_ler_json(dados_dir / "reservas.json"),
        visitantes=_ler_json(dados_dir / "visitantes.json"),
    )


def _carregar(db: Database, dados: DadosIniciais, *, limpar: bool) -> None:
    """Numa única transação: catálogo + reservas e visitantes iniciais."""
    with db.transacao() as conn:
        if limpar:
            sessoes_repo.apagar_todas(conn)  # confirmações caem por ON DELETE CASCADE
            reservas_repo.apagar_todas(conn)
            visitantes_repo.apagar_todos(conn)
        catalogo_repo.substituir_apartamentos(conn, dados.apartamentos)
        catalogo_repo.substituir_areas(conn, dados.areas)
        for r in dados.reservas:
            reservas_repo.registrar_codigo_se_novo(conn, r["codigo"])
            reservas_repo.inserir(
                conn,
                codigo=r["codigo"],
                apartamento=str(r["apartamento"]),
                area=r["area"],
                data=r["data"],
            )
        for v in dados.visitantes:
            visitantes_repo.inserir(
                conn, apartamento=str(v["apartamento"]), nome=v["nome"], data=v["data"]
            )
        conn.execute(f"PRAGMA user_version = {_VERSAO_CARREGADO}")


def inicializar(db: Database, dados_dir: Path) -> bool:
    """Garante schema e, só na primeira vez, carrega o estado inicial.

    Não apaga nada que já exista: é seguro chamar a cada subida da API.
    Retorna True se a carga inicial foi feita agora.
    """
    db.criar_schema()
    with db.conexao() as conn:
        ja_carregado = conn.execute("PRAGMA user_version").fetchone()[0] >= _VERSAO_CARREGADO
    if ja_carregado:
        return False
    _carregar(db, ler_dados_iniciais(dados_dir), limpar=True)
    return True


def _apagar_arquivo_sqlite(path: Path) -> None:
    for sufixo in ("", "-wal", "-shm", "-journal"):
        Path(f"{path}{sufixo}").unlink(missing_ok=True)


def restaurar(db: Database, dados_dir: Path, sessoes_db_path: Path | None = None) -> None:
    """Volta reservas e visitantes ao estado dos JSON e descarta sessões e confirmações.

    O histórico de códigos (codigos_reserva) é preservado, para que códigos já
    emitidos nunca sejam reutilizados. Se `sessoes_db_path` for dado, o banco de
    sessões do ADK é apagado (a API deve estar parada).
    """
    dados = ler_dados_iniciais(dados_dir)  # valida os JSON antes de tocar no banco
    db.criar_schema()
    _carregar(db, dados, limpar=True)
    if sessoes_db_path is not None:
        _apagar_arquivo_sqlite(sessoes_db_path)
