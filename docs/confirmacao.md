# Confirmação de ações e retomada pelo Runner (Google ADK 2.16.0)

Este documento descreve como uma ação que gera cobrança ou libera acesso é interrompida,
confirmada pela API e retomada pelo Runner do ADK. As referências `arquivo:linha` apontam
para o código instalado de `google-adk==2.16.0` (`.venv/lib/python3.12/site-packages/google/adk/`).

## Identificadores

| Identificador | Exemplo | Quem cria | Onde fica | Para que serve |
|---|---|---|---|---|
| `session_id` | `973cd6d9-…` | `SqliteSessionService.create_session` | `data/sessions.db` e tabela `sessoes` | dono da conversa; liga a sessão ao apartamento |
| `call_id` (id da chamada original) | `call_3666994355420809739` | o modelo/ADK, ao chamar `solicitar_reserva` | `confirmacoes.call_id`, `reservas.origem` | identifica a chamada de tool que será reexecutada; chave de idempotência da gravação |
| `id` da confirmação | `adk-b05d192b-…` | ADK, em `generate_request_confirmation_event` | `confirmacoes.id`; é o `id` exposto em `confirmacoes_pendentes` | é o `id` da `FunctionResponse` que retoma a execução |
| `invocation_id` | `e-a296545f-…` | Runner | `confirmacoes.invocation_id` | registro/auditoria; o Runner o recupera sozinho a partir da resposta |

Uma confirmação só é encontrada pela combinação `(session_id, id)` na rota e `(session_id, call_id)`
na tool (índice único `ux_confirmacoes_sessao_call`).

## Caminho completo

```
POST /sessoes/{sid}/mensagens  "Reserve a churrasqueira para 2030-08-15"
│
├─ Runner.run_async(user_id=apto, session_id=sid, new_message=texto)
│   ├─ residencial_aurora_agent → transfer_to_agent(reservas_agent)
│   └─ reservas_agent → solicitar_reserva(area, data)              [call id = call_3666…]
│        └─ tool: domínio devolve "requer_confirmacao"
│             tool_context.request_confirmation(hint, payload={acao, detalhes})
│             tool_context.actions.skip_summarization = True
│             retorna {"status": "aguardando_confirmacao"}          (NADA é gravado)
│   ADK: generate_request_confirmation_event → FunctionCall
│        name="adk_request_confirmation", id="adk-b05d…",
│        args={originalFunctionCall:{id:"call_3666…", name, args}, toolConfirmation:{hint, payload}}
│        long_running_tool_ids={"adk-b05d…"}  → a invocação PAUSA
│
├─ ServicoConversa._registrar_pendencias: grava em `confirmacoes`
│     (id=adk-b05d…, session_id=sid, call_id=call_3666…, invocation_id, acao, detalhes, status=pendente)
└─ 200 {"resposta": "", "confirmacoes_pendentes": [{id: "adk-b05d…", acao, detalhes}]}

           … a API pode ser reiniciada aqui: tudo está em SQLite …

POST /sessoes/{sid}/confirmacoes {"id": "adk-b05d…", "confirmado": true}
│
├─ ConfirmacoesService.responder → UPDATE … WHERE id=? AND session_id=? AND status='pendente'
│     0 linhas → 409 (inexistente, de outra sessão ou já respondida); o Runner NÃO é chamado
│
├─ Runner.run_async(new_message=Content(role="user", parts=[FunctionResponse(
│        id="adk-b05d…", name="adk_request_confirmation", response={"confirmed": true})]))
│   ├─ roteamento: find_agent_to_run → evento que fez a chamada adk-b05d… tem author=reservas_agent
│   │              decide_resume_action: resposta do "user" → ROUTE_TO_AUTHOR → roda reservas_agent
│   ├─ _RequestConfirmationLlmRequestProcessor (no reservas_agent):
│   │     lê a FunctionResponse, acha o originalFunctionCall, valida (tool registrada,
│   │     confirmação pedida no histórico, nome/args iguais) e REEXECUTA solicitar_reserva
│   │     com o MESMO call id e tool_context.tool_confirmation = ToolConfirmation(confirmed=True)
│   └─ tool: domínio exige as DUAS aprovações (`_portao_de_execucao`):
│         banco: confirmação de (sid, call_3666…) = aprovada
│         runtime: tool_context.tool_confirmation.confirmed is True
│         → INSERT (índice único de área/data; origem = call_3666… UNIQUE) → "reservada"
└─ 200 {"resposta": "A churrasqueira foi reservada…", "confirmacoes_pendentes": []}
```

Cadeia de eventos real (Gemini, com reinício da API entre o pedido e a aprovação):

```
                     user | text     | 'Reserve a churrasqueira para 2030-08-15. Já estou confirmando aqui…'
 residencial_aurora_agent | call     | transfer_to_agent         | id=call_3032…
 residencial_aurora_agent | response | transfer_to_agent         | id=call_3032…
           reservas_agent | call     | solicitar_reserva         | id=call_3666994355420809739
           reservas_agent | response | solicitar_reserva         | id=call_3666994355420809739 | aguardando_confirmacao
           reservas_agent | call     | adk_request_confirmation  | id=adk-b05d192b-…
                     user | response | adk_request_confirmation  | id=adk-b05d192b-… | {'confirmed': True}
           reservas_agent | response | solicitar_reserva         | id=call_3666994355420809739 | reservada
           reservas_agent | text     | 'A churrasqueira foi reservada para o dia 15/08/2030…'
```

## Onde isso está no ADK 2.16.0

| Etapa | Código do ADK |
|---|---|
| Tool pede confirmação | `agents/context.py:703` `Context.request_confirmation(hint, payload)` |
| Nome da function call | `utils/_function_call_names.py:21` `REQUEST_CONFIRMATION_FUNCTION_CALL_NAME = 'adk_request_confirmation'` |
| Evento de pausa | `flows/llm_flows/tools/_functions.py:204` `generate_request_confirmation_event` (args `originalFunctionCall`, `toolConfirmation`; `long_running_tool_ids.add(request_id)` na linha 162) |
| Escolha do agente na retomada | `runners.py:1207` → `agents/_agent_router.py:146` `find_agent_to_run` → `:210` `ROUTE_TO_AUTHOR` → `:46` `_resolve_resumed_agent` |
| Regra de roteamento | `flows/llm_flows/core/_resume.py:280` `decide_resume_action`; linha 295: resposta do `user` → `ROUTE_TO_AUTHOR` |
| Validação e reexecução | `flows/llm_flows/tools/_confirmation.py:259` `_RequestConfirmationLlmRequestProcessor` (Step 1: lê a resposta; Step 2: descarta confirmações já consumidas) e `:73` `_resolve_confirmation_targets` (Checks 1–3; pedido dinâmico aceito via `dynamically_requested_fc_ids`, linha 117) |
| Por que reservas/visitantes são `sub_agents` | `tools/agent_tool.py:505` — o `AgentTool` não consegue retomar uma pausa ("nested session is discarded") |

Documentação oficial: <https://adk.dev/tools-custom/confirmation/>. Ela lista `DatabaseSessionService` e
`VertexAiSessionService` como não suportados; usamos `SqliteSessionService`, testado inclusive com reinício.
O `invocation_id` só é exigido quando o App usa *Resume* (`ResumabilityConfig`), que não usamos.

## Decisões e por quê

- **`request_confirmation` manual, não `FunctionTool(require_confirmation=callable)`**: na retomada o ADK reavalia
  o callable (Check 2). Se ele dependesse da disponibilidade da data, quem perdesse a disputa da Garantia 5
  receberia `ValueError` (HTTP 500). O pedido dinâmico é aceito pelo histórico.
- **Duas aprovações para executar** (`app/dominio/operacoes.py`, `_portao_de_execucao`): o status `aprovada`
  no banco (só a rota grava, uma única vez) **e** a `ToolConfirmation` entregue pelo Runner. Aprovar no banco
  sem a retomada não executa nada; uma `FunctionResponse` injetada sem passar pela rota também não.
- **Texto do morador nunca confirma**: só a rota cria a `FunctionResponse`. Com pendência aberta, mensagens
  novas seguem para o modelo normalmente (o morador pode continuar conversando), mas nenhuma frase executa a
  ação: falta a aprovação gravada pela rota e a `ToolConfirmation` do Runner. A pendência continua listada em
  `confirmacoes_pendentes` até ser respondida.
- **Execução única**: UPDATE condicional na rota (reenvio → 409 antes do Runner), descarte de confirmações
  consumidas pelo próprio ADK (Step 2) e gravação idempotente por `origem = call_id`.
- **Sem `ResumabilityConfig`**: a resposta do usuário já é roteada ao autor do pedido (`ROUTE_TO_AUTHOR`),
  inclusive com sessão persistida e após reinício.

## Testes

- `tests/test_confirmacao_retomada.py`: pela API, com SQLite em arquivo e reinício da aplicação —
  pedido com cobrança, nada gravado antes, rejeição, aprovação, reenvio 409, id inexistente 409, outra
  sessão 409, reinício com pendência (aprovar e rejeitar), visitante pendente após reinício, texto nunca
  confirma, aprovação só no banco não executa, execução única conferida nos eventos.
- `tests/test_agentes_adk.py` e `tests/test_agente_principal.py`: Runner real com os agentes.
- `tests/test_garantia1_confirmacao.py`: portão de execução (banco × runtime).
