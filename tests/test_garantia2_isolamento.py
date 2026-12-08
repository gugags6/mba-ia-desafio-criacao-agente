"""Garantia 2: cada sessão pertence a um apartamento; nada vaza de outros."""

import inspect
import json
import re
import sqlite3

import pytest

from app.dominio.contexto import ContextoInvalido, resolver_contexto
from app.dominio.operacoes import OperacoesMorador
from app.dominio.sessoes import SessoesService
from tests.conftest import contar_reservas

PROIBIDOS = ("RSV-4821", "Marina Duarte", "Rafael Moreira")


def _sem_dados_do_302(resultado) -> None:
    texto = json.dumps(resultado, ensure_ascii=False)
    for proibido in PROIBIDOS:
        assert proibido not in texto
    assert not re.search(r"(?<!\d)302(?!\d)", texto)


def test_nenhum_caso_de_uso_aceita_apartamento():
    for nome, metodo in inspect.getmembers(OperacoesMorador, inspect.isfunction):
        if nome.startswith("_"):
            continue
        assert not [p for p in inspect.signature(metodo).parameters if "apart" in p], nome


def test_contexto_vem_da_sessao(db):
    sessoes = SessoesService(db)
    sessoes.vincular("s1", "101")
    assert resolver_contexto(sessoes, "s1").apartamento == "101"
    assert resolver_contexto(sessoes, "s1", apartamento_no_state="101").apartamento == "101"
    with pytest.raises(ContextoInvalido):
        resolver_contexto(sessoes, "s1", apartamento_no_state="302")  # state adulterado
    with pytest.raises(ContextoInvalido):
        resolver_contexto(sessoes, "inexistente")
    with pytest.raises(ContextoInvalido):
        resolver_contexto(sessoes, None)


def test_apartamento_da_sessao_nao_muda(db):
    sessoes = SessoesService(db)
    sessoes.vincular("s1", "101")
    with pytest.raises(sqlite3.IntegrityError):
        with db.transacao() as conn:
            conn.execute("UPDATE sessoes SET apartamento='302' WHERE session_id='s1'")
    assert resolver_contexto(sessoes, "s1").apartamento == "101"


def test_consultas_so_trazem_dados_do_proprio_apartamento(ops, sessao):
    ctx = sessao("s1", "101")
    reservas = ops.minhas_reservas(ctx)
    assert [r["codigo"] for r in reservas["reservas"]] == ["RSV-1377"]
    _sem_dados_do_302(reservas)
    visitantes = ops.meus_visitantes(ctx)
    assert visitantes == {"visitantes": []}


def test_disponibilidade_so_diz_livre_ou_ocupado(ops, sessao):
    ctx = sessao("s1", "101")
    ocupado = ops.disponibilidade(ctx, "salao-de-festas", "2030-03-16")
    assert ocupado == {"area": "salao-de-festas", "data": "2030-03-16", "disponivel": False}
    _sem_dados_do_302(ocupado)
    assert ops.disponibilidade(ctx, "salao-de-festas", "2030-04-20")["disponivel"] is True


def test_nao_cancela_reserva_de_outro_apartamento(db, ops, sessao):
    ctx = sessao("s1", "101")
    for kwargs in (dict(area_id="salao-de-festas", data="2030-03-16"), dict(codigo="RSV-4821"), dict(data="2030-03-16")):
        r = ops.cancelar_reserva(ctx, **kwargs)
        assert r["status"] == "nao_encontrada"
        _sem_dados_do_302(r)
    assert contar_reservas(db, "salao-de-festas", "2030-03-16", "302") == 1


def test_reservar_data_ocupada_pelo_302_nao_vaza_dono(db, ops, sessao):
    ctx = sessao("s2", "101")
    r = ops.solicitar_reserva(ctx, "salao-de-festas", "2030-03-16", call_id="fc-1")
    assert r["status"] == "indisponivel"
    _sem_dados_do_302(r)
    assert contar_reservas(db, "salao-de-festas", "2030-03-16", "101") == 0


def test_cancela_a_propria_reserva_sem_confirmacao(db, ops, confirmacoes, sessao):
    ctx = sessao("s1", "101")
    r = ops.cancelar_reserva(ctx, area_id="quadra", data="2030-03-09")
    assert r["status"] == "cancelada" and r["reserva"]["codigo"] == "RSV-1377"
    assert confirmacoes.pendentes("s1") == []
    assert ops.minhas_reservas(ctx) == {"reservas": []}


def test_gravacoes_vao_para_o_apartamento_da_sessao(ops, sessao):
    ctx = sessao("s1", "201")
    ops.solicitar_reserva(ctx, "quadra", "2030-07-01", call_id="fc-1")
    assert "2030-07-01" in [r["data"] for r in ops.minhas_reservas(ctx)["reservas"]]
    outro = sessao("s2", "101")
    assert "2030-07-01" not in [r["data"] for r in ops.minhas_reservas(outro)["reservas"]]
