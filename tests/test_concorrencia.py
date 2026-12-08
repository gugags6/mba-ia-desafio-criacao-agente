"""Garantia 5: escritas simultâneas, cada uma na própria conexão/thread."""

import threading
from concurrent.futures import ThreadPoolExecutor

from app.dominio.confirmacoes import ConfirmacoesService
from app.dominio.reservas import ReservasService
from app.dominio.sessoes import SessoesService

N = 12


def _simultaneo(funcao, argumentos):
    barreira = threading.Barrier(len(argumentos))

    def tarefa(arg):
        barreira.wait()
        return funcao(arg)

    with ThreadPoolExecutor(max_workers=len(argumentos)) as pool:
        return list(pool.map(tarefa, argumentos))


def test_reservas_simultaneas_mesma_area_e_data_so_uma_vence(db):
    servico = ReservasService(db)
    apartamentos = ["101", "102", "201", "202", "301", "302"] * 2
    resultados = _simultaneo(lambda ap: servico.criar(ap, "salao-de-festas", "2030-05-11"), apartamentos)

    assert sorted(r.status for r in resultados).count("criada") == 1
    assert sum(r.status == "indisponivel" for r in resultados) == N - 1
    with db.conexao() as conn:
        ativas = conn.execute(
            "SELECT count(*) FROM reservas WHERE area='salao-de-festas' AND data='2030-05-11' AND status='ativa'"
        ).fetchone()[0]
    assert ativas == 1


def test_mesma_origem_simultanea_cria_uma_unica_reserva(db):
    servico = ReservasService(db)
    resultados = _simultaneo(lambda _: servico.criar("101", "churrasqueira", "2030-06-01", origem="fc-x"), range(N))
    assert {r.status for r in resultados} == {"criada"}
    assert len({r.reserva.codigo for r in resultados}) == 1


def test_resposta_simultanea_a_mesma_confirmacao_so_uma_vale(db):
    SessoesService(db).vincular("s1", "101")
    servico = ConfirmacoesService(db)
    servico.registrar(id="conf-1", session_id="s1", acao="reservar_area", detalhes={})
    resultados = _simultaneo(lambda _: servico.responder("s1", "conf-1", True), range(N))
    assert sum(r is not None for r in resultados) == 1
