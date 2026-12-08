"""Serviço de reservas.

- Regra 1 / Garantia 5: a exclusividade (área, data) é imposta pelo índice único
  parcial `ux_reservas_area_data_ativa` no momento do INSERT. Uma violação vira o
  resultado de negócio `indisponivel`, nunca uma exceção para o chamador.
- Regra 5: o código é gerado aqui e registrado em `codigos_reserva` (PRIMARY KEY),
  tabela que nunca é apagada; um código já emitido nunca é reutilizado.
- Garantia 2: toda operação recebe o apartamento do chamador e filtra por ele no SQL.
"""

from __future__ import annotations

import secrets
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.dominio.catalogo import CatalogoService
from app.dominio.validacao import validar_data
from app.persistencia.db import Database
from app.persistencia.modelos import Reserva
from app.persistencia.repositorios import reservas as repo

_TENTATIVAS_CODIGO = 50


def gerar_codigo() -> str:
    return f"RSV-{secrets.token_hex(3).upper()}"


@dataclass(frozen=True)
class ResultadoReserva:
    status: Literal["criada", "indisponivel"]
    reserva: Reserva | None = None


@dataclass(frozen=True)
class ResultadoCancelamento:
    status: Literal["cancelada", "nao_encontrada", "ambigua"]
    reserva: Reserva | None = None
    candidatas: list[Reserva] = field(default_factory=list)


class _Indisponivel(Exception):
    """Sinaliza, dentro da transação, que o índice de exclusividade barrou o INSERT."""


def _violou_exclusividade(exc: sqlite3.IntegrityError) -> bool:
    return "reservas.area, reservas.data" in str(exc)


def _violou_origem(exc: sqlite3.IntegrityError) -> bool:
    return "reservas.origem" in str(exc)


class ReservasService:
    def __init__(self, db: Database, gerador_codigo: Callable[[], str] = gerar_codigo) -> None:
        self._db = db
        self._catalogo = CatalogoService(db)
        self._gerar_codigo = gerador_codigo

    def listar(self, apartamento: str) -> list[Reserva]:
        with self._db.conexao() as conn:
            return repo.listar_ativas_do_apartamento(conn, apartamento)

    def data_disponivel(self, area_id: str, data: str) -> bool:
        """Só informa livre/ocupado; nunca de quem é a reserva."""
        area = self._catalogo.area(area_id)
        data = validar_data(data)
        with self._db.conexao() as conn:
            return not repo.existe_ativa(conn, area.id, data)

    def criar(
        self, apartamento: str, area_id: str, data: str, *, origem: str | None = None
    ) -> ResultadoReserva:
        """Grava a reserva de forma atômica.

        `origem` é uma chave de idempotência: repetir a chamada com a mesma origem
        devolve a reserva já criada, sem gravar outra.
        """
        area = self._catalogo.area(area_id)
        data = validar_data(data)
        try:
            with self._db.transacao() as conn:
                if origem is not None and (existente := repo.obter_por_origem(conn, origem)):
                    return ResultadoReserva("criada", existente)
                codigo = self._novo_codigo(conn)
                repo.registrar_codigo(conn, codigo)
                try:
                    repo.inserir(
                        conn,
                        codigo=codigo,
                        apartamento=apartamento,
                        area=area.id,
                        data=data,
                        origem=origem,
                    )
                except sqlite3.IntegrityError as exc:
                    if _violou_exclusividade(exc):
                        raise _Indisponivel from exc  # ROLLBACK (inclusive do código)
                    raise
                return ResultadoReserva("criada", repo.obter(conn, codigo))
        except _Indisponivel:
            return ResultadoReserva("indisponivel")
        except sqlite3.IntegrityError as exc:
            # Outra execução com a mesma origem gravou primeiro: idempotência.
            if origem is not None and _violou_origem(exc):
                with self._db.conexao() as conn:
                    return ResultadoReserva("criada", repo.obter_por_origem(conn, origem))
            raise

    def _novo_codigo(self, conn: sqlite3.Connection) -> str:
        for _ in range(_TENTATIVAS_CODIGO):
            codigo = self._gerar_codigo()
            if not repo.codigo_ja_emitido(conn, codigo):
                return codigo
        raise RuntimeError("não foi possível gerar um código de reserva inédito")

    def cancelar(
        self,
        apartamento: str,
        *,
        codigo: str | None = None,
        area_id: str | None = None,
        data: str | None = None,
    ) -> ResultadoCancelamento:
        """Cancela uma reserva ATIVA do próprio apartamento.

        Reservas de outros apartamentos simplesmente não são encontradas: o filtro
        por apartamento está no SQL, e o resultado não revela se ela existe.
        """
        codigo = codigo.strip().upper() if codigo else None
        area = self._catalogo.area(area_id).id if area_id else None
        data = validar_data(data) if data else None
        if not (codigo or area or data):
            return ResultadoCancelamento("nao_encontrada")
        with self._db.transacao() as conn:
            candidatas = repo.buscar_ativas_do_apartamento(
                conn, apartamento, codigo=codigo, area=area, data=data
            )
            if not candidatas:
                return ResultadoCancelamento("nao_encontrada")
            if len(candidatas) > 1:
                return ResultadoCancelamento("ambigua", candidatas=candidatas)
            alvo = candidatas[0]
            repo.cancelar(conn, alvo.codigo, apartamento)
            return ResultadoCancelamento("cancelada", repo.obter(conn, alvo.codigo))
