"""Sessões do ADK persistidas em SQLite sobrevivem a uma nova instância do serviço (reinício)."""

from google.adk.events.event import Event
from google.genai import types

from app.persistencia.sessoes_adk import criar_session_service


async def test_sessao_e_eventos_persistem_entre_instancias(tmp_path):
    path = tmp_path / "sessions.db"
    servico = criar_session_service(path)
    sessao = await servico.create_session(app_name="aurora", user_id="101", state={"apartamento": "101"})
    evento = Event(
        invocation_id="inv-1", author="user",
        content=types.Content(role="user", parts=[types.Part(text="olá")]),
    )
    await servico.append_event(sessao, evento)
    await servico.close()

    reiniciado = criar_session_service(path)  # simula o reinício da API
    recuperada = await reiniciado.get_session(app_name="aurora", user_id="101", session_id=sessao.id)
    assert recuperada is not None
    assert recuperada.state["apartamento"] == "101"
    assert [e.content.parts[0].text for e in recuperada.events] == ["olá"]
    await reiniciado.close()
