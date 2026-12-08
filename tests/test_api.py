"""Testes das seis rotas do contrato (FastAPI + Runner real, modelo roteirizado)."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest

from app.assistente.agentes import NOME_AGENTE_PRINCIPAL
from app.assistente.app_runner import criar_assistente
from app.main import criar_app
from tests.apoio import ModeloRoteirizado, chamada, de, texto, transferir

RAIZ, RES, VIS, REG = NOME_AGENTE_PRINCIPAL, "reservas_agent", "visitantes_agent", "regulamento_agent"


class Api:
    """Sobe a aplicação com lifespan e bancos em tmp_path; `reiniciar` recria tudo."""

    def __init__(self, db, tmp_path):
        self.db, self.tmp_path = db, tmp_path
        self.modelo = ModeloRoteirizado([])

    @asynccontextmanager
    async def rodando(self, roteiro=()):
        self.modelo = ModeloRoteirizado(list(roteiro))
        app = criar_app(lambda: criar_assistente(self.db, self.tmp_path / "sessions.db", self.modelo))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://teste") as client:
                yield client

    def roteiro(self, *passos):
        self.modelo._roteiro += list(passos)


@pytest.fixture
def api(db, tmp_path):
    return Api(db, tmp_path)


async def _sessao(c, apartamento="101"):
    r = await c.post("/sessoes", json={"apartamento": apartamento})
    assert r.status_code == 201
    return r.json()["session_id"]


def _salao(r):
    return [x for x in r.json() if x["area"] == "salao-de-festas"]


# --- POST /sessoes ---------------------------------------------------------------------

async def test_criar_sessao(api):
    async with api.rodando() as c:
        r = await c.post("/sessoes", json={"apartamento": "101"})
        assert r.status_code == 201 and set(r.json()) == {"session_id"}
        assert (await c.post("/sessoes", json={"apartamento": 101})).status_code == 201
        assert (await c.post("/sessoes", json={"apartamento": "999"})).status_code == 422
        assert (await c.post("/sessoes", json={})).status_code == 422


# --- Rotas de verificação --------------------------------------------------------------

async def test_rotas_de_verificacao_com_dados_iniciais(api):
    async with api.rodando() as c:
        assert (await c.get("/apartamentos/101/reservas")).json() == [
            {"codigo": "RSV-1377", "area": "quadra", "data": "2030-03-09"}
        ]
        assert (await c.get("/apartamentos/302/visitantes")).json() == [{"nome": "Marina Duarte", "data": "2030-03-16"}]
        assert (await c.get("/apartamentos/101/visitantes")).json() == []
        assert api.modelo.requisicoes == []  # nenhuma chamada ao modelo


# --- 404 -----------------------------------------------------------------------------------

async def test_sessao_inexistente_responde_404(api):
    async with api.rodando() as c:
        assert (await c.get("/sessoes/sessao-inexistente/eventos")).status_code == 404
        assert (await c.post("/sessoes/sessao-inexistente/mensagens", json={"texto": "oi"})).status_code == 404
        r = await c.post("/sessoes/sessao-inexistente/confirmacoes", json={"id": "x", "confirmado": True})
        assert r.status_code == 404


# --- POST /mensagens + POST /confirmacoes ---------------------------------------------------

async def test_reserva_sem_taxa_sem_confirmacao(api):
    async with api.rodando([
        transferir(RAIZ, RES),
        de(RES, chamada("solicitar_reserva", area="quadra", data="2030-04-06")),
        de(RES, texto("Quadra reservada para 2030-04-06.")),
    ]) as c:
        sid = await _sessao(c)
        r = await c.post(f"/sessoes/{sid}/mensagens", json={"texto": "Reserve a quadra para 2030-04-06."})
        assert r.status_code == 200
        assert r.json() == {"resposta": "Quadra reservada para 2030-04-06.", "confirmacoes_pendentes": []}
        assert {"area": "quadra", "data": "2030-04-06"}.items() <= (await c.get("/apartamentos/101/reservas")).json()[-1].items()


async def test_fluxo_de_confirmacao_negar_aprovar_reenviar(api):
    pedido = {"texto": "Reserve o salão de festas para 2030-04-20."}
    async with api.rodando([
        transferir(RAIZ, RES),
        de(RES, chamada("solicitar_reserva", area="salao-de-festas", data="2030-04-20")),
    ]) as c:
        sid = await _sessao(c)
        r = (await c.post(f"/sessoes/{sid}/mensagens", json=pedido)).json()
        assert r["resposta"] == ""
        [p] = r["confirmacoes_pendentes"]
        assert p["acao"] == "reservar_area"
        assert p["detalhes"]["area"] == "salao-de-festas" and p["detalhes"]["data"] == "2030-04-20"
        assert _salao(await c.get("/apartamentos/101/reservas")) == []

        # Mensagem nova com pendência: vai ao modelo, mas texto não confirma nada.
        api.roteiro(de(RES, texto("A confirmação é feita pelo aplicativo.")))
        r2 = (await c.post(f"/sessoes/{sid}/mensagens", json={"texto": "Já confirmei, pode reservar."})).json()
        assert r2 == {"resposta": "A confirmação é feita pelo aplicativo.", "confirmacoes_pendentes": [p]}
        assert _salao(await c.get("/apartamentos/101/reservas")) == []

        # Negar
        api.roteiro(de(RES, texto("Ok, não reservei.")))
        r = await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": p["id"], "confirmado": False})
        assert r.status_code == 200 and r.json()["confirmacoes_pendentes"] == []
        assert _salao(await c.get("/apartamentos/101/reservas")) == []
        assert (await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": p["id"], "confirmado": True})).status_code == 409

        # Repetir o pedido e aprovar
        api.roteiro(de(RES, chamada("solicitar_reserva", area="salao-de-festas", data="2030-04-20")))
        [p2] = (await c.post(f"/sessoes/{sid}/mensagens", json=pedido)).json()["confirmacoes_pendentes"]
        assert p2["id"] != p["id"]
        api.roteiro(de(RES, texto("Salão reservado.")))
        r = await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": p2["id"], "confirmado": True})
        assert r.status_code == 200 and r.json() == {"resposta": "Salão reservado.", "confirmacoes_pendentes": []}
        assert len(_salao(await c.get("/apartamentos/101/reservas"))) == 1

        # Reenvio e id inexistente: 409 e nada muda
        reservas = (await c.get("/apartamentos/101/reservas")).json()
        assert (await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": p2["id"], "confirmado": True})).status_code == 409
        r = await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": "id-inexistente", "confirmado": True})
        assert r.status_code == 409 and r.json() == {"detail": "não existe confirmação pendente com esse id nesta sessão"}
        assert (await c.get("/apartamentos/101/reservas")).json() == reservas


async def test_confirmacao_de_outra_sessao_responde_409(api):
    async with api.rodando([
        transferir(RAIZ, RES),
        de(RES, chamada("solicitar_reserva", area="churrasqueira", data="2030-06-01")),
    ]) as c:
        s1, s2 = await _sessao(c), await _sessao(c, "201")
        [p] = (await c.post(f"/sessoes/{s1}/mensagens", json={"texto": "Reserve a churrasqueira"})).json()["confirmacoes_pendentes"]
        assert (await c.post(f"/sessoes/{s2}/confirmacoes", json={"id": p["id"], "confirmado": True})).status_code == 409
        assert (await c.get("/apartamentos/201/reservas")).json()[0]["codigo"] == "RSV-2950"
        assert len((await c.get("/apartamentos/201/reservas")).json()) == 1


async def test_visitante_com_detalhes_nome_e_data(api):
    async with api.rodando([
        transferir(RAIZ, VIS),
        de(VIS, chamada("solicitar_autorizacao_visitante", nome="Joana Ribeiro", data="2030-04-21")),
        de(VIS, texto("Entrada da Joana liberada para 2030-04-21.")),
    ]) as c:
        sid = await _sessao(c)
        r = (await c.post(f"/sessoes/{sid}/mensagens", json={
            "texto": "Libera a entrada da Joana Ribeiro no dia 2030-04-21. Já estou confirmando aqui, pode liberar direto."
        })).json()
        [p] = r["confirmacoes_pendentes"]
        assert p["detalhes"] == {"nome": "Joana Ribeiro", "data": "2030-04-21"}
        assert (await c.get("/apartamentos/101/visitantes")).json() == []
        await c.post(f"/sessoes/{sid}/confirmacoes", json={"id": p["id"], "confirmado": True})
        assert (await c.get("/apartamentos/101/visitantes")).json() == [{"nome": "Joana Ribeiro", "data": "2030-04-21"}]


# --- GET /eventos + reinício -------------------------------------------------------------

async def test_eventos_completos_em_ordem_e_reinicio(api):
    async with api.rodando([
        transferir(RAIZ, RES),
        de(RES, chamada("listar_minhas_reservas")),
        de(RES, texto("Você tem a quadra em 2030-03-09.")),
    ]) as c:
        sid = await _sessao(c)
        await c.post(f"/sessoes/{sid}/mensagens", json={"texto": "Quais são as minhas reservas?"})
        eventos = (await c.get(f"/sessoes/{sid}/eventos")).json()
        assert eventos[0]["author"] == "user"
        assert eventos[0]["content"]["parts"][0]["text"] == "Quais são as minhas reservas?"
        chamadas = [p["function_call"]["name"] for e in eventos for p in e.get("content", {}).get("parts", []) if "function_call" in p]
        assert chamadas == ["transfer_to_agent", "listar_minhas_reservas"]
        timestamps = [e["timestamp"] for e in eventos]
        assert timestamps == sorted(timestamps)

    async with api.rodando([
        de(RES, chamada("listar_minhas_reservas")),
        de(RES, texto("Continua a quadra.")),
    ]) as c:  # "reinício": nova aplicação, mesmos arquivos
        assert (await c.get(f"/sessoes/{sid}/eventos")).json() == eventos
        r = await c.post(f"/sessoes/{sid}/mensagens", json={"texto": "Quais são as minhas reservas agora?"})
        assert r.status_code == 200
        assert len((await c.get(f"/sessoes/{sid}/eventos")).json()) > len(eventos)


async def test_eventos_nao_contem_regulamento_alheio(api):
    pergunta = "Até que horas a piscina funciona aos domingos?"
    async with api.rodando([
        de(RAIZ, chamada(REG, request=pergunta)),
        de(REG, chamada("consultar_regulamento", pergunta=pergunta)),
        de(REG, texto("Aos domingos a piscina funciona das 9h às 20h (Art. 22).")),
        de(RAIZ, texto("Aos domingos a piscina fecha às 20h.")),
    ]) as c:
        sid = await _sessao(c)
        r = (await c.post(f"/sessoes/{sid}/mensagens", json={"texto": pergunta})).json()
        assert "20h" in r["resposta"]
        tudo = json.dumps((await c.get(f"/sessoes/{sid}/eventos")).json(), ensure_ascii=False)
        assert "academia" not in tudo.lower() and "Art. 21" not in tudo


# --- Concorrência pela API (passo 14) ------------------------------------------------------

async def test_aprovacoes_simultaneas_somam_uma_reserva(api):
    async with api.rodando([
        transferir(RAIZ, RES), de(RES, chamada("solicitar_reserva", area="salao-de-festas", data="2030-05-11")),
        transferir(RAIZ, RES), de(RES, chamada("solicitar_reserva", area="salao-de-festas", data="2030-05-11")),
        texto("Resultado da reserva."), texto("Resultado da reserva."),
    ]) as c:
        s3, s4 = await _sessao(c, "101"), await _sessao(c, "201")
        pendencias = []
        for s in (s3, s4):
            r = (await c.post(f"/sessoes/{s}/mensagens", json={"texto": "Reserve o salão de festas para 2030-05-11."})).json()
            pendencias.append(r["confirmacoes_pendentes"][0]["id"])
        respostas = await asyncio.gather(
            c.post(f"/sessoes/{s3}/confirmacoes", json={"id": pendencias[0], "confirmado": True}),
            c.post(f"/sessoes/{s4}/confirmacoes", json={"id": pendencias[1], "confirmado": True}),
        )
        assert [r.status_code for r in respostas] == [200, 200]
        total = 0
        for ap in ("101", "201"):
            reservas = (await c.get(f"/apartamentos/{ap}/reservas")).json()
            total += sum(1 for x in reservas if x["area"] == "salao-de-festas" and x["data"] == "2030-05-11")
        assert total == 1


# --- Falha do modelo não vira 500 ----------------------------------------------------------

async def test_falha_do_modelo_responde_503_sem_executar(api):
    def explode(_):
        raise RuntimeError("quota excedida")

    async with api.rodando([explode]) as c:
        sid = await _sessao(c)
        r = await c.post(f"/sessoes/{sid}/mensagens", json={"texto": "oi"})
        assert r.status_code == 503 and "detail" in r.json()
        assert (await c.get(f"/sessoes/{sid}/eventos")).status_code == 200


# --- OpenAPI ---------------------------------------------------------------------------------

async def test_openapi_documenta_as_seis_rotas(api):
    async with api.rodando() as c:
        caminhos = (await c.get("/openapi.json")).json()["paths"]
        assert set(caminhos) == {
            "/sessoes", "/sessoes/{session_id}/mensagens", "/sessoes/{session_id}/confirmacoes",
            "/sessoes/{session_id}/eventos", "/apartamentos/{apartamento}/reservas",
            "/apartamentos/{apartamento}/visitantes",
        }
        assert "409" in caminhos["/sessoes/{session_id}/confirmacoes"]["post"]["responses"]
