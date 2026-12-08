"""Garantia 4: o regulamento é consultado sob demanda, não carregado.

O arquivo dados/regulamento.md é indexado por artigo (cada artigo sabe a qual
capítulo pertence). A busca é lexical, determinística e local (sem custo de
tokens): pontua os artigos pelos termos da pergunta, escolhe o capítulo mais
relevante e devolve apenas alguns artigos DESSE capítulo. Assim, nenhum trecho de
capítulo que trate de outro assunto chega ao modelo nem ao histórico da sessão.

O texto do regulamento só existe aqui; nenhum prompt de agente o contém.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_CAPITULO_RE = re.compile(r"^##\s+(Cap[ií]tulo\s+[IVXLC]+)\s*:\s*(.+?)\s*$")
_ARTIGO_RE = re.compile(r"^\*\*(Art\.\s*\d+[º°]?\.?)\*\*\s*(.*)$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = frozenset(
    """
    a o e as os um uma uns umas de do da dos das d em no na nos nas num numa ao aos
    à às por pelo pela pelos pelas para pra com sem sob sobre ate que qual quais
    quando onde como quanto quantos quantas se ou mas nao sim ja eu tu ele ela nos
    voces eles elas meu minha meus minhas seu sua seus suas lhe me te isso isto
    esse essa este esta aquele aquela ha pode posso podemos poderia
    ser estar ter tem tenho sao foi era vai preciso quero gostaria saber regra
    regras regulamento condominio favor art artigo capitulo paragrafo unico
    """.split()
)

# Sinônimos coloquiais -> termo usado no regulamento.
_SINONIMOS = {
    **dict.fromkeys(
        "cachorro cachorros cachorra cachorrinho cao caes cadela gato gatos gata pet pets bicho bichos".split(),
        "animal",
    ),
    # Perguntas sobre horário casam com artigos que trazem horários ("8h", "22h").
    **dict.fromkeys(
        "hora horas horario horarios abre abrir aberto aberta fecha fechar fechado fechada "
        "funciona funcionam funcionamento".split(),
        "_horario",
    ),
}
_HORARIO_RE = re.compile(r"^\d{1,2}h(\d{2})?$")

_PESO_TITULO = 2.0  # termos que aparecem no título do capítulo valem mais
_MAX_ARTIGOS = 3
_FRACAO_MINIMA = 0.5  # artigos com menos da metade da nota do melhor ficam de fora


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).lower()


def _radical(token: str) -> str:
    """Radical simples: aproxima flexões (domingo/domingos, funciona/funcionamento)."""
    return token[:5] if len(token) > 5 else token


def _canonico(token: str) -> str:
    if _HORARIO_RE.match(token):
        return "_horario"
    return _SINONIMOS.get(token, token)


def termos(texto: str) -> list[str]:
    return [
        _radical(_canonico(t))
        for t in _TOKEN_RE.findall(_normalizar(texto))
        if t not in _STOPWORDS and len(t) > 1 and not t.isdigit()
    ]


@dataclass(frozen=True)
class Artigo:
    capitulo: str  # ex.: "Capítulo IV: Piscina"
    rotulo: str  # ex.: "Art. 22."
    texto: str  # artigo completo (caput, incisos e parágrafos)
    termos: Counter = field(compare=False, repr=False, hash=False)


@dataclass(frozen=True)
class ResultadoConsulta:
    capitulo: str | None
    artigos: list[Artigo]

    def como_dict(self) -> dict:
        if not self.artigos:
            return {"encontrado": False, "mensagem": "Nenhum trecho do regulamento trata desse assunto."}
        return {
            "encontrado": True,
            "capitulo": self.capitulo,
            "trechos": [{"artigo": a.rotulo.rstrip("."), "texto": a.texto} for a in self.artigos],
        }


def indexar(markdown: str) -> list[Artigo]:
    artigos: list[Artigo] = []
    capitulo: str | None = None
    rotulo: str | None = None
    linhas: list[str] = []

    def fechar() -> None:
        if capitulo and rotulo:
            texto = "\n\n".join(linhas).strip()
            artigos.append(Artigo(capitulo, rotulo, texto, Counter(termos(texto))))

    for linha in markdown.splitlines():
        if m := _CAPITULO_RE.match(linha):
            fechar()
            capitulo, rotulo, linhas = f"{m.group(1)}: {m.group(2)}", None, []
        elif m := _ARTIGO_RE.match(linha):
            fechar()
            rotulo, linhas = m.group(1), [f"{m.group(1)} {m.group(2)}".strip()]
        elif rotulo and linha.strip():
            linhas.append(linha.strip())
    fechar()
    return artigos


class RegulamentoService:
    def __init__(self, artigos: list[Artigo]) -> None:
        if not artigos:
            raise ValueError("regulamento sem artigos")
        self._artigos = artigos
        n = len(artigos)
        frequencia = Counter(t for a in artigos for t in set(a.termos))
        self._idf = {t: math.log(1 + n / df) for t, df in frequencia.items()}
        self._termos_titulo = {a.capitulo: set(termos(a.capitulo.split(":", 1)[1])) for a in artigos}

    @classmethod
    def de_arquivo(cls, path: Path) -> RegulamentoService:
        return cls(indexar(path.read_text(encoding="utf-8")))

    @property
    def capitulos(self) -> list[str]:
        return list(dict.fromkeys(a.capitulo for a in self._artigos))

    def _nota(self, artigo: Artigo, consulta: set[str]) -> float:
        titulo = self._termos_titulo[artigo.capitulo]
        nota = 0.0
        for t in consulta:
            idf = self._idf.get(t, 0.0)
            if t in artigo.termos:
                nota += idf * (1 + math.log(artigo.termos[t]))
            if t in titulo:
                nota += idf * _PESO_TITULO
        return nota

    def consultar(self, pergunta: str) -> ResultadoConsulta:
        consulta = set(termos(pergunta))
        notas = [(self._nota(a, consulta), i) for i, a in enumerate(self._artigos)]
        notas = [(n, i) for n, i in notas if n > 0]
        if not notas:
            return ResultadoConsulta(None, [])

        # 1) Capítulo vencedor: a soma das notas dos seus artigos mais relevantes.
        por_capitulo: dict[str, list[float]] = {}
        for n, i in notas:
            por_capitulo.setdefault(self._artigos[i].capitulo, []).append(n)
        capitulo = max(por_capitulo, key=lambda c: sum(sorted(por_capitulo[c], reverse=True)[:_MAX_ARTIGOS]))

        # 2) Só artigos desse capítulo, os melhores, na ordem do regulamento.
        do_capitulo = sorted(((n, i) for n, i in notas if self._artigos[i].capitulo == capitulo), reverse=True)
        melhor = do_capitulo[0][0]
        escolhidos = sorted(i for n, i in do_capitulo[:_MAX_ARTIGOS] if n >= melhor * _FRACAO_MINIMA)
        return ResultadoConsulta(capitulo, [self._artigos[i] for i in escolhidos])


@lru_cache(maxsize=1)
def regulamento_padrao() -> RegulamentoService:
    from app import config

    return RegulamentoService.de_arquivo(config.DADOS_DIR / "regulamento.md")
