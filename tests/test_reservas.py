"""Repositório e serviço de reservas: exclusividade, códigos, cancelamento e isolamento."""

import sqlite3

import pytest

from app.dominio.reservas import ReservasService
from app.dominio.validacao import DadoInvalido
from app.persistencia.repositorios import reservas as repo

CODIGOS_INICIAIS = {"RSV-1377", "RSV-4821", "RSV-2950"}


# --- Restrições no banco (repositório, sem regra de negócio) ---------------------

def test_indice_unico_impede_duas_reservas_ativas_na_mesma_area_e_data(db):
    with db.transacao() as conn:
        repo.registrar_codigo(conn, "T-1")
        with pytest.raises(sqlite3.IntegrityError, match="reservas.area, reservas.data"):
            repo.inserir(conn, codigo="T-1", apartamento="101", area="salao-de-festas", data="2030-03-16")


def test_reserva_cancelada_libera_a_data(db):
    with db.transacao() as conn:
        assert repo.cancelar(conn, "RSV-4821", "302")
        repo.registrar_codigo(conn, "T-2")
        repo.inserir(conn, codigo="T-2", apartamento="101", area="salao-de-festas", data="2030-03-16")


def test_codigo_de_reserva_cancelada_nao_pode_ser_reutilizado(db):
    with db.transacao() as conn:
        assert repo.cancelar(conn, "RSV-1377", "101")
    with pytest.raises(sqlite3.IntegrityError):
        with db.transacao() as conn:
            repo.registrar_codigo(conn, "RSV-1377")
    with pytest.raises(sqlite3.IntegrityError):
        with db.transacao() as conn:
            repo.inserir(conn, codigo="RSV-1377", apartamento="101", area="quadra", data="2031-01-01")


def test_reserva_exige_codigo_emitido_area_e_apartamento_existentes(db):
    for kwargs in (
        dict(codigo="NUNCA-EMITIDO", apartamento="101", area="quadra", data="2031-01-01"),
        dict(codigo="RSV-1377", apartamento="999", area="quadra", data="2031-01-02"),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            with db.transacao() as conn:
                repo.inserir(conn, **kwargs)


def test_reserva_cancelada_nao_pode_ser_reativada(db):
    with db.transacao() as conn:
        repo.cancelar(conn, "RSV-1377", "101")
    with pytest.raises(sqlite3.IntegrityError, match="reativada"):
        with db.transacao() as conn:
            conn.execute("UPDATE reservas SET status='ativa', cancelada_em=NULL WHERE codigo='RSV-1377'")


def test_falha_na_transacao_desfaz_tudo(db):
    with pytest.raises(RuntimeError):
        with db.transacao() as conn:
            repo.registrar_codigo(conn, "T-ROLLBACK")
            raise RuntimeError
    with db.conexao() as conn:
        assert not repo.codigo_ja_emitido(conn, "T-ROLLBACK")


# --- Serviço ------------------------------------------------------------------

def test_criar_reserva_gera_codigo_novo_e_registra_no_historico(db):
    r = ReservasService(db).criar("101", "quadra", "2030-04-06")
    assert r.status == "criada"
    assert r.reserva.codigo not in CODIGOS_INICIAIS and r.reserva.codigo.startswith("RSV-")
    with db.conexao() as conn:
        assert repo.codigo_ja_emitido(conn, r.reserva.codigo)


def test_data_ocupada_retorna_indisponivel_sem_dados_do_dono(db):
    servico = ReservasService(db)
    assert servico.data_disponivel("salao-de-festas", "2030-03-16") is False
    assert servico.data_disponivel("salao-de-festas", "2030-04-20") is True
    r = servico.criar("101", "salao-de-festas", "2030-03-16")
    assert r.status == "indisponivel" and r.reserva is None
    assert [x.codigo for x in servico.listar("302")] == ["RSV-4821"]


def test_gerador_nunca_reutiliza_codigo_ja_emitido(db):
    sequencia = iter(["RSV-1377", "RSV-4821", "RSV-NOVO1"])
    servico = ReservasService(db, gerador_codigo=lambda: next(sequencia))
    servico.cancelar("101", codigo="RSV-1377")
    assert servico.criar("101", "quadra", "2030-04-06").reserva.codigo == "RSV-NOVO1"


def test_tentativa_indisponivel_nao_consome_codigo(db):
    servico = ReservasService(db, gerador_codigo=lambda: "RSV-ROLLBACK")
    assert servico.criar("101", "salao-de-festas", "2030-03-16").status == "indisponivel"
    with db.conexao() as conn:
        assert not repo.codigo_ja_emitido(conn, "RSV-ROLLBACK")


def test_criar_com_mesma_origem_e_idempotente(db):
    servico = ReservasService(db)
    a = servico.criar("101", "salao-de-festas", "2030-04-20", origem="call-1")
    b = servico.criar("101", "salao-de-festas", "2030-04-20", origem="call-1")
    assert a.reserva.codigo == b.reserva.codigo
    assert [x.area for x in servico.listar("101")].count("salao-de-festas") == 1


def test_cancelar_somente_reserva_do_proprio_apartamento(db):
    servico = ReservasService(db)
    r = servico.cancelar("101", area_id="salao-de-festas", data="2030-03-16")
    assert r.status == "nao_encontrada" and r.reserva is None and r.candidatas == []
    assert servico.cancelar("101", codigo="RSV-4821").status == "nao_encontrada"
    assert [x.codigo for x in servico.listar("302")] == ["RSV-4821"]

    ok = servico.cancelar("101", area_id="quadra", data="2030-03-09")
    assert ok.status == "cancelada" and ok.reserva.status == "cancelada"
    assert servico.listar("101") == []
    assert servico.cancelar("101", codigo="RSV-1377").status == "nao_encontrada"


def test_cancelamento_ambiguo_nao_cancela_nada(db):
    servico = ReservasService(db)
    servico.criar("101", "quadra", "2030-04-06")
    r = servico.cancelar("101", area_id="quadra")
    assert r.status == "ambigua" and len(r.candidatas) == 2
    assert len(servico.listar("101")) == 2


@pytest.mark.parametrize("area,data", [("piscina", "2030-04-06"), ("quadra", "06/04/2030"), ("quadra", "2030-02-30")])
def test_entradas_invalidas(db, area, data):
    with pytest.raises(DadoInvalido):
        ReservasService(db).criar("101", area, data)
