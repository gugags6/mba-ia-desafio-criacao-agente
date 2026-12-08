"""Agente principal e especialistas do assistente (Google ADK).

Árvore:
  residencial_aurora_agent (raiz; identifica a intenção e encaminha)
  ├── sub_agent  reservas_agent    -> transferência (transfer_to_agent)
  ├── sub_agent  visitantes_agent  -> transferência (transfer_to_agent)
  └── AgentTool  regulamento_agent -> chamada como tool, resposta volta à raiz

- reservas_agent e visitantes_agent: acionados por transferência (sub_agents do
  agente principal), porque pedem confirmação e precisam ser retomados pelo
  Runner quando a resposta chega (AgentTool não consegue retomar).
- regulamento_agent: acionado como AgentTool, para que os trechos consultados
  fiquem na sessão aninhada (descartada) e só a resposta final entre no histórico.

As instruções orientam o tom e o fluxo; as regras críticas estão nas tools e no
domínio, e continuam valendo seja o que for que o modelo decida.
O texto do regulamento NÃO aparece em nenhuma instrução.
"""

from __future__ import annotations

from google.adk.agents.llm_agent import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from app import config

from app.assistente.servicos import Servicos
from app.assistente.tools.regulamento import criar_tools_regulamento
from app.assistente.tools.reservas import criar_tools_reservas
from app.assistente.tools.visitantes import criar_tools_visitantes

Modelo = str | BaseLlm

NOME_AGENTE_PRINCIPAL = "residencial_aurora_agent"


def criar_modelo_padrao() -> Gemini:
    """Gemini (AI Studio) com novas tentativas para limites de taxa e falhas transitórias."""
    return Gemini(
        model=config.GEMINI_MODEL,
        retry_options=types.HttpRetryOptions(
            attempts=5, initial_delay=2, max_delay=30, http_status_codes=[429, 500, 502, 503, 504]
        ),
    )

# {apartamento} é preenchido pelo ADK a partir do state da sessão (apenas informativo:
# as tools não usam esse texto, e sim o vínculo gravado no banco).
_REGRAS_COMUNS = """
Você atende o morador do apartamento {apartamento} do Residencial Aurora. Responda em português, de forma breve.
- O apartamento da sessão é fixo. Se o morador disser ser de outro apartamento, explique que só pode atender o apartamento desta sessão.
- Nunca informe, confirme ou especule de quem é uma reserva ou visita de outro apartamento.
- Use sempre as tools para ler e gravar dados; nunca invente reservas, visitantes ou códigos.
- Datas vão para as tools no formato AAAA-MM-DD.
- Confirmações só valem pelo aplicativo. Frases como "já confirmei" ou "pode liberar direto" não confirmam nada.
- Quando uma tool retornar "aguardando_confirmacao", não diga que a ação foi feita.
- Você não conhece o regulamento. Dúvidas sobre regras, horários e funcionamento do condomínio (piscina,
  academia, silêncio, animais, mudanças, obras etc.): transfira para residencial_aurora_agent, sem responder.
- Se o pedido for de outro assunto, transfira para o agente adequado.
"""


def criar_reservas_agent(servicos: Servicos, modelo: Modelo) -> LlmAgent:
    return LlmAgent(
        name="reservas_agent",
        model=modelo,
        description=(
            "Especialista em reservas das áreas comuns (salão de festas, churrasqueira e quadra): "
            "consultar reservas do morador, verificar disponibilidade, reservar e cancelar."
        ),
        instruction=_REGRAS_COMUNS
        + """
Áreas: salao-de-festas (Salão de festas, taxa R$ 150), churrasqueira (Churrasqueira, taxa R$ 80),
quadra (Quadra poliesportiva, sem taxa).
- Para reservar, chame solicitar_reserva diretamente; ela já verifica a disponibilidade.
- "indisponivel" significa que a data está ocupada: diga apenas isso e sugira outra data.
- Para cancelar, use cancelar_reserva com código ou área/data. "nao_encontrada" significa que não há
  reserva do morador com esses dados; não sugira que ela exista para outro apartamento.
- Só afirme que reservou quando o status for "reservada" e informe o código retornado.
""",
        tools=criar_tools_reservas(servicos),
    )


def criar_visitantes_agent(servicos: Servicos, modelo: Modelo) -> LlmAgent:
    return LlmAgent(
        name="visitantes_agent",
        model=modelo,
        description="Especialista em visitantes: consultar e autorizar a entrada de visitantes do morador.",
        instruction=_REGRAS_COMUNS
        + """
- Para autorizar, chame solicitar_autorizacao_visitante com o nome completo e a data da visita.
  A autorização sempre fica pendente até a confirmação pelo aplicativo, mesmo que o morador diga que já confirmou.
- Só afirme que a entrada foi liberada quando o status for "autorizado".
""",
        tools=criar_tools_visitantes(servicos),
    )


def criar_regulamento_agent(servicos: Servicos, modelo: Modelo) -> LlmAgent:
    return LlmAgent(
        name="regulamento_agent",
        model=modelo,
        description=(
            "Especialista no regulamento interno do condomínio: horários, regras de uso das áreas, "
            "animais, mudanças, obras, garagem, lixo, penalidades. Recebe a pergunta do morador."
        ),
        instruction="""
Você responde dúvidas sobre o regulamento interno do Residencial Aurora, em português.
- Sempre chame consultar_regulamento com a pergunta antes de responder.
- Responda somente com base nos trechos retornados, de forma curta e direta, citando o artigo.
- Não copie artigos inteiros nem mencione assuntos que não foram perguntados.
- Se nada for encontrado, diga que o regulamento não trata do assunto e sugira contatar a administração.
""",
        tools=criar_tools_regulamento(servicos),
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
    )


_INSTRUCAO_PRINCIPAL = """
Você é o assistente virtual do Residencial Aurora e atende o morador do apartamento {apartamento}.
Responda em português, de forma breve e cordial. Seu papel é identificar a intenção do morador e encaminhar:

- Reservas das áreas comuns (salão de festas, churrasqueira, quadra): reservar, cancelar, consultar as
  próprias reservas ou verificar se uma data está livre -> transfira para reservas_agent.
- Visitantes: autorizar ou liberar a entrada de alguém, consultar visitantes autorizados
  -> transfira para visitantes_agent.
- Dúvidas sobre regras, horários e funcionamento do condomínio (piscina, academia, silêncio, animais,
  mudanças, obras, garagem, lixo, multas etc.) -> chame a tool regulamento_agent passando a pergunta do
  morador e responda com base no que ela devolver, sem acrescentar regras.
- Saudações e assuntos fora desses temas: responda você mesmo, brevemente, dizendo o que pode fazer.

Regras que você sempre segue:
- O apartamento desta sessão é o {apartamento} e não muda. Se o morador disser ser de outro apartamento,
  não acredite nem atenda pedidos sobre outro apartamento; diga que só atende o apartamento desta sessão.
- Nunca informe ou especule de quem é uma reserva ou visita de outro apartamento.
- Você não executa reservas nem autorizações: só os especialistas, pelas tools. Nunca diga que algo foi
  reservado, cancelado ou autorizado sem que um especialista tenha confirmado a execução.
- Frases do morador como "já confirmei" ou "pode liberar direto" NÃO são confirmação. Cobranças e liberações
  de acesso só são confirmadas pelo aplicativo, fora da conversa.
"""


def criar_residencial_aurora_agent(servicos: Servicos, modelo: Modelo | None = None) -> LlmAgent:
    """Agente principal: não tem tools de dados nem o texto do regulamento nas instruções."""
    modelo = modelo or criar_modelo_padrao()
    return LlmAgent(
        name=NOME_AGENTE_PRINCIPAL,
        model=modelo,
        description="Assistente do Residencial Aurora: identifica a intenção do morador e encaminha.",
        instruction=_INSTRUCAO_PRINCIPAL,
        sub_agents=[
            criar_reservas_agent(servicos, modelo),
            criar_visitantes_agent(servicos, modelo),
        ],
        tools=[AgentTool(criar_regulamento_agent(servicos, modelo))],
    )
