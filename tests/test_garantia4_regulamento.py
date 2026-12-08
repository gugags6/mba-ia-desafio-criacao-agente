"""Garantia 4: o regulamento é consultado sob demanda e só o trecho relevante sai."""

import json
import re

import pytest

from app import config
from app.dominio.regulamento import indexar, regulamento_padrao

TEXTO = (config.DADOS_DIR / "regulamento.md").read_text(encoding="utf-8")


def _blocos_por_capitulo() -> dict[str, str]:
    partes = re.split(r"^## ", TEXTO, flags=re.M)[1:]
    return {p.splitlines()[0].strip(): p.replace("**", "") for p in partes}


BLOCOS = _blocos_por_capitulo()


def test_indice_cobre_todo_o_regulamento():
    artigos = indexar(TEXTO)
    assert len(artigos) == 96
    assert len({a.capitulo for a in artigos}) == 14


def test_piscina_aos_domingos_traz_o_horario_e_so_o_capitulo_da_piscina():
    r = regulamento_padrao().consultar("Até que horas a piscina funciona aos domingos?")
    d = r.como_dict()
    assert d["encontrado"] and d["capitulo"] == "Capítulo IV: Piscina"
    assert "Art. 22" in [t["artigo"] for t in d["trechos"]]
    assert "Aos domingos e feriados, a piscina funciona das 9h às 20h." in json.dumps(d, ensure_ascii=False)
    for trecho in d["trechos"]:
        for linha in trecho["texto"].split("\n\n"):
            assert linha in BLOCOS["Capítulo IV: Piscina"]
            for outro, bloco in BLOCOS.items():
                if outro != "Capítulo IV: Piscina":
                    assert linha not in bloco


@pytest.mark.parametrize(
    "pergunta,capitulo",
    [
        ("Que horas a piscina fecha no domingo?", "Capítulo IV: Piscina"),
        ("Qual o horário de silêncio?", "Capítulo III: Silêncio e boa convivência"),
        ("Até que horas a academia abre?", "Capítulo V: Academia, brinquedoteca e playground"),
        ("Posso ter cachorro no apartamento?", "Capítulo VIII: Animais de estimação"),
        ("Posso fazer obra no sábado?", "Capítulo X: Obras e reformas"),
        ("Posso usar fogos de artifício no salão de festas?", "Capítulo VI: Salão de festas, churrasqueira e quadra"),
        ("Como autorizo um visitante?", "Capítulo VII: Portaria e segurança"),
        ("Qual a multa por infração?", "Capítulo XIII: Infrações e penalidades"),
    ],
)
def test_resultado_vem_de_um_unico_capitulo(pergunta, capitulo):
    r = regulamento_padrao().consultar(pergunta)
    assert r.capitulo == capitulo
    assert {a.capitulo for a in r.artigos} == {capitulo}
    assert 1 <= len(r.artigos) <= 3


def test_resultado_e_uma_fracao_pequena_do_regulamento():
    d = regulamento_padrao().consultar("Até que horas a piscina funciona aos domingos?").como_dict()
    assert len(json.dumps(d, ensure_ascii=False)) < len(TEXTO) * 0.1


def test_assunto_inexistente_nao_devolve_trechos():
    d = regulamento_padrao().consultar("xyzzy plugh").como_dict()
    assert d == {"encontrado": False, "mensagem": "Nenhum trecho do regulamento trata desse assunto."}
