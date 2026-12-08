"""Garantia 5: dois moradores, uma reserva — exclusividade no instante da gravação."""

import threading
from concurrent.futures import ThreadPoolExecutor

from tests.conftest import contar_reservas

SALAO, DATA = "salao-de-festas", "2030-05-11"


def _aprovados(ops, confirmacoes, sessao, pares):
    """Cada sessão pede o salão, recebe pendência e tem a confirmação aprovada."""
    contextos = []
    for session_id, apartamento in pares:
        ctx = sessao(session_id, apartamento)
        r = ops.solicitar_reserva(ctx, SALAO, DATA, call_id=f"fc-{session_id}")
        assert r["status"] == "requer_confirmacao"  # data livre para todos no momento do pedido
        confirmacoes.registrar(
            id=f"conf-{session_id}", session_id=session_id, acao=r["acao"], detalhes=r["detalhes"], call_id=f"fc-{session_id}"
        )
        assert confirmacoes.responder(session_id, f"conf-{session_id}", True) is not None
        contextos.append(ctx)
    return contextos


def _retomar_simultaneamente(ops, contextos):
    barreira = threading.Barrier(len(contextos))

    def retomar(ctx):
        barreira.wait()
        return ops.solicitar_reserva(ctx, SALAO, DATA, call_id=f"fc-{ctx.session_id}", confirmacao_runtime=True)

    with ThreadPoolExecutor(max_workers=len(contextos)) as pool:
        return list(pool.map(retomar, contextos))  # uma exceção aqui falharia o teste


def test_duas_aprovacoes_simultaneas_uma_vence_outra_recebe_indisponivel(db, ops, confirmacoes, sessao):
    contextos = _aprovados(ops, confirmacoes, sessao, [("s3", "101"), ("s4", "201")])
    resultados = _retomar_simultaneamente(ops, contextos)
    assert sorted(r["status"] for r in resultados) == ["indisponivel", "reservada"]
    assert contar_reservas(db, SALAO, DATA) == 1


def test_muitas_aprovacoes_simultaneas(db, ops, confirmacoes, sessao):
    pares = [(f"s{i}", ap) for i, ap in enumerate(["101", "102", "201", "202", "301", "302"] * 2)]
    resultados = _retomar_simultaneamente(ops, _aprovados(ops, confirmacoes, sessao, pares))
    assert [r["status"] for r in resultados].count("reservada") == 1
    assert all(r["status"] in {"reservada", "indisponivel"} for r in resultados)
    assert contar_reservas(db, SALAO, DATA) == 1


def test_perdedor_recebe_resultado_de_negocio_sem_dados_do_vencedor(db, ops, confirmacoes, sessao):
    contextos = _aprovados(ops, confirmacoes, sessao, [("s3", "101"), ("s4", "201")])
    vencedor = ops.solicitar_reserva(contextos[1], SALAO, DATA, call_id="fc-s4", confirmacao_runtime=True)
    perdedor = ops.solicitar_reserva(contextos[0], SALAO, DATA, call_id="fc-s3", confirmacao_runtime=True)
    assert vencedor["status"] == "reservada"
    assert perdedor["status"] == "indisponivel"
    assert "reserva" not in perdedor and "201" not in str(perdedor)
