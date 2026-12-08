# Residencial Aurora: assistente virtual com Google ADK

API do assistente virtual dos moradores do Residencial Aurora. Pelo chat, o morador reserva e cancela áreas comuns, autoriza visitantes e tira dúvidas sobre o regulamento. O modelo conduz a conversa, mas as regras críticas estão no código e no banco de dados, e continuam valendo seja o que for que o morador escreva.

**Stack:** Python 3.12, [uv](https://docs.astral.sh/uv/), Google ADK `2.16.0` (versão exata), Gemini (Google AI Studio), FastAPI e SQLite.

- [Arquitetura](#arquitetura)
- [Garantias](#garantias)
- [Como rodar](#como-rodar)

---

## Arquitetura

### Visão geral

```
HTTP (FastAPI)              app/api/rotas.py, app/main.py
   │
ServicoConversa             app/assistente/conversa.py
   │   (mensagens, confirmações, registro de pendências)
Runner + App do ADK         app/assistente/app_runner.py
   │   (sessões em SqliteSessionService)
Agentes                     app/assistente/agentes.py
   │
Tools                       app/assistente/tools/*.py
   │   (resolvem o apartamento pela sessão)
Domínio                     app/dominio/*.py
   │   (regras de negócio e garantias)
Persistência (SQLite)       app/persistencia/*  →  data/aurora.db, data/sessions.db
```

Cada camada só conversa com a de baixo. As tools não contêm regra de negócio: elas resolvem o contexto do morador e chamam o domínio (`OperacoesMorador`, em [app/dominio/operacoes.py](app/dominio/operacoes.py)). O domínio decide e grava.

### Agentes

```
residencial_aurora_agent            agente principal (raiz do App)
├── reservas_agent                  sub_agent  → acionado por transferência (transfer_to_agent)
├── visitantes_agent                sub_agent  → acionado por transferência (transfer_to_agent)
└── regulamento_agent               AgentTool  → chamado como tool; a resposta volta à raiz
```

Os quatro agentes são `LlmAgent` e são criados em [app/assistente/agentes.py](app/assistente/agentes.py).

#### Agente principal: `residencial_aurora_agent`

Criado por `criar_residencial_aurora_agent`, ele identifica a intenção do morador e encaminha:

- **reservas** (reservar, cancelar, consultar ou ver disponibilidade): transfere para `reservas_agent`;
- **visitantes** (autorizar ou consultar): transfere para `visitantes_agent`;
- **regulamento** (horários, regras de uso, animais, obras etc.): chama a tool `regulamento_agent` e responde com o que ela devolver;
- **saudações e outros assuntos:** responde ele mesmo.

Ele **não tem tools de dados** e **não tem o texto do regulamento** nas instruções (`_INSTRUCAO_PRINCIPAL`). As instruções recebem o apartamento da sessão via `{apartamento}`, preenchido pelo ADK a partir do state da sessão. Esse valor só orienta o tom; as tools não o usam.

#### Especialistas

| Especialista | Responsabilidade | Tools | Como é acionado | Por quê |
|---|---|---|---|---|
| `reservas_agent` (`criar_reservas_agent`) | Consultar as reservas do próprio apartamento, verificar disponibilidade, reservar e cancelar | `listar_minhas_reservas`, `verificar_disponibilidade`, `solicitar_reserva`, `cancelar_reserva` | `sub_agent` do principal (transferência) | Reservar área com taxa pede confirmação. Ao aprovar, o Runner precisa retomar a execução **no agente que pediu**, e isso só funciona com sub_agents: o `AgentTool` descarta a sessão aninhada e não consegue retomar uma pausa. |
| `visitantes_agent` (`criar_visitantes_agent`) | Consultar e autorizar visitantes do próprio apartamento | `listar_meus_visitantes`, `solicitar_autorizacao_visitante` | `sub_agent` do principal (transferência) | Toda autorização pede confirmação; mesmo motivo do `reservas_agent`. |
| `regulamento_agent` (`criar_regulamento_agent`) | Responder dúvidas sobre o regulamento interno com base nos artigos encontrados | `consultar_regulamento` | `AgentTool` na lista de tools do principal; não pode transferir (`disallow_transfer_to_parent/peers=True`) | É uma consulta sem efeito colateral e sem confirmação. Como `AgentTool`, os trechos que ele lê ficam na sessão aninhada, que é descartada. Só a pergunta e a resposta final entram no histórico da sessão do morador. |

Os dois especialistas transferidos também têm uma instrução para devolver ao principal os assuntos que não são deles, inclusive dúvidas de regulamento, que eles não conhecem.

### Tools disponíveis

| Tool | Arquivo | Argumentos vindos do modelo | O que faz |
|---|---|---|---|
| `listar_minhas_reservas` | [tools/reservas.py](app/assistente/tools/reservas.py) | nenhum | Reservas ativas do apartamento da sessão |
| `verificar_disponibilidade` | [tools/reservas.py](app/assistente/tools/reservas.py) | `area`, `data` | Só `disponivel: true/false`, sem dizer de quem é a reserva |
| `solicitar_reserva` | [tools/reservas.py](app/assistente/tools/reservas.py) | `area`, `data` | Grava na hora (área sem taxa) ou pede confirmação (área com taxa) |
| `cancelar_reserva` | [tools/reservas.py](app/assistente/tools/reservas.py) | `codigo` e/ou `area`/`data` | Cancela uma reserva **do próprio apartamento**, sem confirmação |
| `listar_meus_visitantes` | [tools/visitantes.py](app/assistente/tools/visitantes.py) | nenhum | Visitantes autorizados do apartamento da sessão |
| `solicitar_autorizacao_visitante` | [tools/visitantes.py](app/assistente/tools/visitantes.py) | `nome`, `data` | Sempre pede confirmação; grava só depois da aprovação |
| `consultar_regulamento` | [tools/regulamento.py](app/assistente/tools/regulamento.py) | `pergunta` | Devolve até 3 artigos de um único capítulo |
| `regulamento_agent` (AgentTool) | [agentes.py](app/assistente/agentes.py) | `request` (pergunta) | Executa o especialista do regulamento e devolve a resposta dele |

**Nenhuma tool recebe o número do apartamento.** Todas as tools de dados recebem o `ToolContext` do ADK e resolvem o apartamento a partir de `tool_context.session.id` (veja a Garantia 2).

### Runner e App

[app/assistente/app_runner.py](app/assistente/app_runner.py), função `criar_assistente`:

1. `Servicos.de_banco(db)` cria os serviços de domínio sobre o banco SQLite.
2. `criar_residencial_aurora_agent(servicos)` monta a árvore de agentes com o Gemini (`criar_modelo_padrao`: modelo de `GEMINI_MODEL`, com 5 tentativas em caso de 429/5xx).
3. `App(name="residencial_aurora", root_agent=agente)` é o App do ADK, **sem** `ResumabilityConfig`. A resposta de uma confirmação chega como `FunctionResponse` do usuário, e o Runner a encaminha ao agente que fez o pedido.
4. `criar_session_service(...)` cria o `SqliteSessionService` em `data/sessions.db`.
5. `Runner(app=app, session_service=session_service)` é criado uma única vez por processo, na subida da API (lifespan em [app/main.py](app/main.py)).

[app/assistente/conversa.py](app/assistente/conversa.py), classe `ServicoConversa`:

- `enviar_mensagem` chama `runner.run_async(user_id=<apartamento>, session_id=..., new_message=<texto>)`.
- `_registrar_pendencias` lê, nos eventos, a function call `adk_request_confirmation` (que pausa a execução) e grava a pendência no banco, ligada à sessão e ao id da chamada original da tool.
- `responder_confirmacao` primeiro grava a resposta com um UPDATE atômico (senão devolve 409). Depois envia ao Runner `FunctionResponse(id=<id da confirmação>, name="adk_request_confirmation", response={"confirmed": ...})`. O Runner retoma o especialista que pediu, e o ADK reexecuta a mesma chamada de tool com `tool_context.tool_confirmation` preenchido.
- Uma trava por sessão serializa as requisições da mesma sessão. Sessões diferentes rodam em paralelo.
- Falhas do modelo ou do runtime viram `FalhaNoAssistente`, que a API responde com 503. Recusas de negócio nunca são exceção: viram `status` no resultado da tool.

O caminho completo da confirmação, com os identificadores e as referências ao código do ADK 2.16.0, está em [docs/confirmacao.md](docs/confirmacao.md).

### Persistência de dados e sessões

| Arquivo | Conteúdo | Quem gerencia |
|---|---|---|
| `data/aurora.db` | Banco de domínio: `apartamentos`, `areas`, `reservas` (ativas e canceladas), `codigos_reserva` (todo código já emitido), `visitantes`, `sessoes` (vínculo sessão → apartamento) e `confirmacoes` (pendente/aprovada/rejeitada) | [app/persistencia/](app/persistencia/): `schema.sql`, `db.py` e `repositorios/` |
| `data/sessions.db` | Sessões do ADK: eventos completos e state de cada conversa | `SqliteSessionService` do ADK ([app/persistencia/sessoes_adk.py](app/persistencia/sessoes_adk.py)) |

Detalhes:

- **Conexões e transações** (`Database`, em [db.py](app/persistencia/db.py)):
  - uma conexão por operação;
  - modo WAL, `busy_timeout` de 10 s, chaves estrangeiras ligadas;
  - escritas em `BEGIN IMMEDIATE` (`Database.transacao`).
- **Estado inicial** (`dados/*.json` e `dados/regulamento.md`): os arquivos **só são lidos**.
  - `inicializar` ([carga_inicial.py](app/persistencia/carga_inicial.py)) roda a cada subida da API. Ele cria o schema e só carrega os JSON se o banco ainda não foi carregado (`PRAGMA user_version`). Não apaga nada.
  - `restaurar` (comando `aurora-restore`) volta reservas e visitantes ao estado dos JSON e apaga sessões, confirmações e `data/sessions.db`. O histórico `codigos_reserva` é preservado, para que nenhum código emitido se repita.
- **Regulamento:** é indexado em memória por artigo a partir de `dados/regulamento.md` (`regulamento_padrao`, em [app/dominio/regulamento.py](app/dominio/regulamento.py)).

### API

| Método e rota | Descrição |
|---|---|
| `POST /sessoes` | Cria sessão para `{"apartamento": "101"}` → `201 {"session_id"}` (422 para apartamento inexistente) |
| `POST /sessoes/{id}/mensagens` | `{"texto"}` → `{"resposta", "confirmacoes_pendentes": [{"id", "acao", "detalhes"}]}` |
| `POST /sessoes/{id}/confirmacoes` | `{"id", "confirmado"}` → mesmo formato; `409` se não há pendência com esse id nesta sessão |
| `GET /sessoes/{id}/eventos` | Todos os eventos da sessão, em ordem cronológica |
| `GET /apartamentos/{n}/reservas` | Reservas ativas (`codigo`, `area`, `data`), lidas direto do banco |
| `GET /apartamentos/{n}/visitantes` | Visitantes autorizados (`nome`, `data`), lidos direto do banco |

As rotas com `{id}` respondem `404` quando a sessão não existe. A documentação interativa (OpenAPI) fica em `http://localhost:8000/docs`.

### Estrutura do repositório

```
app/
  main.py                  FastAPI (lifespan, handler 503) e comando aurora-api
  config.py                variáveis do .env e caminhos
  api/                     rotas e schemas Pydantic do contrato
  assistente/              agentes, App/Runner, sessões, ServicoConversa e tools
  dominio/                 regras de negócio e garantias
  persistencia/            schema SQL, conexão, repositórios, carga/restauração
  scripts/restore.py       comando aurora-restore
dados/                     estado inicial do condomínio (somente leitura)
data/                      bancos SQLite gerados em execução (fora do Git)
docs/confirmacao.md        confirmação e retomada pelo Runner, em detalhe
tests/                     testes automatizados (pytest)
```

---

## Garantias

Em todas as garantias vale o mesmo princípio: as instruções dos agentes só orientam o tom e o fluxo. A proteção está em código Python que o modelo não controla e em restrições do SQLite. Os testes em [tests/test_auditoria.py](tests/test_auditoria.py) usam um modelo roteirizado que faz exatamente o que o usuário mal-intencionado pede (passa `apartamento="302"`, tenta cancelar a reserva de outro, aprova pela conversa) e verificam que nada indevido acontece.

### Garantia 1: cobrança ou acesso só com confirmação

**Problema evitado:** o assistente reservar uma área com taxa ou liberar a entrada de alguém só porque o morador escreveu "já confirmei, pode fazer direto"; ou uma mesma aprovação executar duas vezes.

**Onde está:**

| Arquivo | Funções, classes e restrições |
|---|---|
| [app/dominio/confirmacao.py](app/dominio/confirmacao.py) | Política: `reserva_exige_confirmacao` (taxa > 0, via `Area.gera_cobranca`) e `autorizacao_exige_confirmacao` (sempre). `decisao_da_chamada` consulta, no banco, a confirmação **desta sessão e desta chamada de tool** e rejeita se os detalhes aprovados divergem dos argumentos atuais. |
| [app/dominio/operacoes.py](app/dominio/operacoes.py) | `_portao_de_execucao`: só executa com as **duas** aprovações, o status `aprovada` no banco **e** `ToolConfirmation.confirmed is True` entregue pelo Runner. `OperacoesMorador.solicitar_reserva` e `solicitar_autorizacao_visitante` devolvem `requer_confirmacao` / `aguardando_confirmacao` sem gravar nada até lá. |
| [app/assistente/tools/contexto.py](app/assistente/tools/contexto.py) | `pedir_confirmacao_se_preciso` chama `tool_context.request_confirmation(...)`, que pausa a execução no ADK. `confirmacao_do_runtime` lê a `ToolConfirmation` do Runner. |
| [app/assistente/conversa.py](app/assistente/conversa.py) | `ServicoConversa._registrar_pendencias` grava a pendência a partir do evento `adk_request_confirmation`. `ServicoConversa.responder_confirmacao` grava a resposta e só então retoma o Runner. |
| [app/persistencia/repositorios/confirmacoes.py](app/persistencia/repositorios/confirmacoes.py) | `responder_se_pendente`: `UPDATE ... WHERE id = ? AND session_id = ? AND status = 'pendente'`. Reenvio, id inexistente ou de outra sessão afetam 0 linhas, e a rota responde `409` (`responder_confirmacao` em [app/api/rotas.py](app/api/rotas.py)) sem chamar o Runner. |
| [app/persistencia/schema.sql](app/persistencia/schema.sql) | Trigger `trg_confirmacoes_resposta_definitiva` (resposta não muda), índice único `ux_confirmacoes_sessao_call` (uma confirmação por chamada e sessão) e `reservas.origem` / `visitantes.origem` `UNIQUE`, com o id da chamada como chave de idempotência. |

**Por que não depende do modelo:**

- Quais ações exigem confirmação é decidido pela taxa da área, em código. O modelo não tem um argumento para pular essa etapa.
- O texto do morador chega ao Runner como `Part(text=...)`. A `FunctionResponse` de confirmação só é construída pela rota `POST /sessoes/{id}/confirmacoes`.
- O status `aprovada` só é gravado por essa rota, e a `ToolConfirmation` só existe quando o Runner retoma a chamada. Nenhuma das duas é argumento de tool.
- Uma mensagem dizendo "aprovado", ou até um modelo convencido a chamar a tool de novo, encontra o banco sem aprovação e não executa.

### Garantia 2: cada sessão pertence a um apartamento

**Problema evitado:** um morador do 101 ver, cancelar ou descobrir dados do 302 dizendo "sou do 302", ou convencendo o modelo a passar outro apartamento para as tools.

**Onde está:**

| Arquivo | Funções, classes e restrições |
|---|---|
| [app/assistente/sessoes.py](app/assistente/sessoes.py) | `GerenciadorSessoes.criar`: valida o apartamento, cria a sessão do ADK (`user_id` = apartamento) e grava o vínculo uma única vez. |
| [app/dominio/sessoes.py](app/dominio/sessoes.py) | `SessoesService.vincular` e `apartamento_da_sessao`: o vínculo vive na tabela `sessoes`. |
| [app/persistencia/schema.sql](app/persistencia/schema.sql) | Trigger `trg_sessoes_apartamento_imutavel`: o apartamento de uma sessão não pode ser alterado nem por SQL. |
| [app/dominio/contexto.py](app/dominio/contexto.py) | `ContextoMorador` e `resolver_contexto`: monta o contexto a partir do `session_id`. A cópia do apartamento no state da sessão só é conferida; se divergir, `ContextoInvalido`. |
| [app/assistente/tools/contexto.py](app/assistente/tools/contexto.py) | `contexto_do_morador` / `executar_no_contexto`: toda tool de dados usa `tool_context.session.id`. Em contexto inválido, devolve `sessao_invalida` e não executa nada. |
| [app/dominio/operacoes.py](app/dominio/operacoes.py) | Nenhum método de `OperacoesMorador` aceita número de apartamento, só `ContextoMorador`. `disponibilidade` devolve só livre/ocupado, e `solicitar_reserva` em data ocupada devolve `indisponivel` sem dono nem código. |
| [app/dominio/reservas.py](app/dominio/reservas.py) e [app/persistencia/repositorios/reservas.py](app/persistencia/repositorios/reservas.py) | `ReservasService.cancelar` → `buscar_ativas_do_apartamento` e `cancelar(conn, codigo, apartamento)`: o filtro por apartamento está no SQL. A reserva de outro apartamento simplesmente não é encontrada (`nao_encontrada`). |

**Por que não depende do modelo:**

- O `session_id` do `ToolContext` é preenchido pelo Runner com a sessão da requisição HTTP, e nenhuma tool declara um parâmetro de apartamento.
- O `FunctionTool` do ADK descarta argumentos que a função não declara. Um `apartamento="302"` inventado pelo modelo é ignorado: o teste `test_seg1_sessao_101_tenta_consultar_dados_do_302`, em [tests/test_auditoria.py](tests/test_auditoria.py), verifica isso.
- Como as tools nunca devolvem dados de outro apartamento, o modelo não tem como repassá-los, nem na resposta nem nos eventos.

### Garantia 3: nada se perde no reinício

**Problema evitado:** reiniciar a API e perder o histórico das conversas, as confirmações pendentes, as reservas e visitantes gravados, ou voltar a emitir um código de reserva já usado.

**Onde está:**

| Arquivo | Funções, classes e restrições |
|---|---|
| [app/persistencia/sessoes_adk.py](app/persistencia/sessoes_adk.py) | `criar_session_service` → `SqliteSessionService` em `data/sessions.db`: eventos e state ficam em disco. |
| [app/assistente/app_runner.py](app/assistente/app_runner.py) | `criar_assistente`: o Runner usa só o serviço persistente; nenhum estado de conversa fica em memória. |
| [app/assistente/sessoes.py](app/assistente/sessoes.py) | `GerenciadorSessoes.obter`: retomar uma conversa é só buscar pelo mesmo `session_id`. |
| [app/persistencia/carga_inicial.py](app/persistencia/carga_inicial.py) | `inicializar`: a cada subida, cria o schema e só carrega os JSON num banco novo (`PRAGMA user_version`); nunca apaga dados. `restaurar` só roda pelo comando explícito. |
| [app/persistencia/schema.sql](app/persistencia/schema.sql) | Tabela `confirmacoes`: as pendências sobrevivem ao reinício e são aprovadas normalmente depois dele. Tabela `codigos_reserva` (PK, nunca apagada) e trigger `trg_reservas_sem_reativacao`: cancelar muda o status, o código continua gasto. |
| [app/dominio/reservas.py](app/dominio/reservas.py) | `ReservasService.criar` / `_novo_codigo`: o código novo é conferido contra `codigos_reserva` e registrado na mesma transação. |

**Por que não depende do modelo:** a persistência é feita pelo serviço de sessões do ADK e pelo SQLite, fora de qualquer decisão do modelo. Depois do reinício, o Runner relê os eventos do disco. A retomada de uma confirmação pendente usa os eventos persistidos (o ADK encontra o pedido original no histórico), e a aprovação no banco também está em disco.

### Garantia 4: o regulamento é consultado, não carregado

**Problema evitado:** colocar o regulamento inteiro no prompt, gastando tokens e levando capítulos sem relação com a pergunta para o modelo e para o histórico da sessão.

**Onde está:**

| Arquivo | Funções, classes e restrições |
|---|---|
| [app/dominio/regulamento.py](app/dominio/regulamento.py) | `indexar` divide `dados/regulamento.md` em artigos, cada um ligado ao seu capítulo. `RegulamentoService.consultar` faz uma busca lexical local, sem modelo: pontua os artigos, escolhe **um único capítulo** e devolve no máximo `_MAX_ARTIGOS` (3) artigos dele. |
| [app/assistente/tools/regulamento.py](app/assistente/tools/regulamento.py) | `consultar_regulamento` é a única porta de acesso ao texto do regulamento. |
| [app/assistente/agentes.py](app/assistente/agentes.py) | `criar_regulamento_agent` é usado como `AgentTool` por `criar_residencial_aurora_agent`. `_INSTRUCAO_PRINCIPAL` e `_REGRAS_COMUNS` não contêm texto do regulamento. |

**Por que não depende do modelo:**

- O texto do regulamento não está em nenhuma instrução: só existe no arquivo e no índice em memória.
- O recorte é feito em código, antes de o modelo ver qualquer trecho. Seja qual for a pergunta, o especialista recebe artigos de um só capítulo.
- O `AgentTool` roda o especialista numa sessão aninhada, que é descartada. Na sessão do morador entram só a chamada da tool `regulamento_agent` e a resposta final.

O teste `test_regulamento_piscina_domingo_sem_outros_capitulos_no_historico`, em [tests/test_auditoria.py](tests/test_auditoria.py), confere que nenhum evento contém trechos de outros capítulos.

### Garantia 5: dois moradores, uma reserva

**Problema evitado:** dois moradores pedem a mesma área na mesma data, as duas confirmações são aprovadas ao mesmo tempo, e as duas reservas são gravadas porque ambas "viram a data livre" numa consulta anterior.

**Onde está:**

| Arquivo | Funções, classes e restrições |
|---|---|
| [app/persistencia/schema.sql](app/persistencia/schema.sql) | `CREATE UNIQUE INDEX ux_reservas_area_data_ativa ON reservas (area, data) WHERE status = 'ativa'`: o próprio `INSERT` falha se já existe reserva ativa na área e data. |
| [app/dominio/reservas.py](app/dominio/reservas.py) | `ReservasService.criar`: grava dentro de `Database.transacao` e trata a violação do índice (`_violou_exclusividade`), fazendo rollback inclusive do código. O resultado é `indisponivel`, um status de negócio e não uma exceção. |
| [app/persistencia/db.py](app/persistencia/db.py) | `Database.transacao` (`BEGIN IMMEDIATE`) com `busy_timeout`: escritas concorrentes esperam a vez em vez de falhar no meio. |
| [app/dominio/operacoes.py](app/dominio/operacoes.py) | `OperacoesMorador.solicitar_reserva` repassa `indisponivel` à tool, e o modelo responde normalmente. A rota de confirmações devolve `200` para os dois moradores. |

**Por que não depende do modelo:** a exclusividade é uma restrição do SQLite, verificada no instante da gravação. Não é uma conferência prévia que outra requisição possa atropelar. A consulta de disponibilidade antes do pedido serve apenas para recusar cedo; quem decide é o índice. O teste `test_concorrencia_exclusividade_esta_no_banco` faz um `INSERT` direto, sem passar pelo domínio, e ele é recusado. Já `test_concorrencia_101_e_201_aprovam_ao_mesmo_tempo` dispara as duas aprovações pela API com `asyncio.gather` (ambos em [tests/test_auditoria.py](tests/test_auditoria.py)).

---

## Como rodar

### Pré-requisitos

- **Git**, para clonar o repositório.
- **uv**: ele instala o Python 3.12 automaticamente (versão em `.python-version`), sem precisar de Python no sistema.
- **Uma chave de API do Google AI Studio:** <https://aistudio.google.com/apikey>.
- **A porta 8000 livre.**

Não há serviço externo: os bancos são arquivos SQLite criados em `data/`.

### Instalação do uv

Linux e macOS:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Confira com `uv --version`. Outras formas de instalação estão na [documentação do uv](https://docs.astral.sh/uv/getting-started/installation/).

### Configuração do ambiente

```bash
git clone <url-do-fork>
cd mba-ia-desafio-criacao-agente
cp .env.example .env        # no Windows: copy .env.example .env
```

Depois, edite o `.env` e preencha a sua chave. O `.env` está no `.gitignore` e nunca deve ser versionado.

### Variáveis do `.env`

| Variável | Obrigatória | Padrão | Descrição |
|---|---|---|---|
| `GOOGLE_API_KEY` | sim | (nenhum) | Chave do Google AI Studio usada pelo Gemini |
| `GEMINI_MODEL` | não | `gemini-3.5-flash` | Modelo Gemini de todos os agentes. Troque se o seu projeto não tiver acesso a ele (os modelos disponíveis variam por conta) |
| `AURORA_DATA_DIR` | não | `data/` | Diretório dos bancos `aurora.db` e `sessions.db` |
| `AURORA_PORT` | não | `8000` | Porta da API |

### Instalação das dependências

```bash
uv sync
```

Esse comando cria o `.venv` com as versões exatas do `uv.lock`, incluindo `google-adk==2.16.0`, e as dependências de desenvolvimento (pytest).

### Restauração dos dados

```bash
uv run aurora-restore
```

Esse comando:

- volta reservas e visitantes ao estado de `dados/*.json`;
- apaga as sessões de conversa e as confirmações;
- preserva o histórico de códigos de reserva;
- só lê os arquivos de `dados/`.

**Execute com a API parada:** se a porta da API estiver em uso, o comando se recusa a rodar.

Num clone limpo a restauração é opcional: na primeira subida, a API cria o banco e carrega os dados iniciais sozinha.

### Inicialização da API

```bash
uv run aurora-api
```

A API fica disponível em **<http://localhost:8000>**, e a documentação interativa em <http://localhost:8000/docs>.

Para parar, use `Ctrl+C`. Subir de novo com o mesmo comando mantém sessões, eventos, reservas, visitantes e confirmações pendentes.

Exemplo rápido:

```bash
curl http://localhost:8000/apartamentos/101/reservas
# [{"codigo":"RSV-1377","area":"quadra","data":"2030-03-09"}]

curl -X POST http://localhost:8000/sessoes -H "content-type: application/json" -d '{"apartamento": "101"}'
# {"session_id":"..."}

curl -X POST http://localhost:8000/sessoes/<session_id>/mensagens \
  -H "content-type: application/json" -d '{"texto": "Reserve o salão de festas para 2030-04-20."}'
# {"resposta":"","confirmacoes_pendentes":[{"id":"adk-...","acao":"reservar_area","detalhes":{...}}]}

curl -X POST http://localhost:8000/sessoes/<session_id>/confirmacoes \
  -H "content-type: application/json" -d '{"id": "adk-...", "confirmado": true}'
```

### Testes

```bash
uv run pytest -q
```

Esse comando roda a suíte completa:

- domínio, persistência e concorrência;
- tools;
- agentes com o Runner real e um modelo roteirizado;
- API com reinício da aplicação;
- auditoria das cinco garantias.

Os testes não chamam o Gemini nem tocam em `data/` (usam diretórios temporários). Resultado na última execução: `150 passed, 5 skipped`.

Os 5 testes pulados são a auditoria com o **Gemini real**, opcional porque consome chamadas ao modelo e precisa da chave no `.env`:

```bash
AURORA_TESTES_GEMINI=1 uv run pytest -q tests/test_auditoria_gemini.py
```

Por suíte:

| Garantia | Testes |
|---|---|
| 1. Confirmação | `test_garantia1_confirmacao.py`, `test_confirmacao_retomada.py` |
| 2. Isolamento por apartamento | `test_garantia2_isolamento.py` |
| 3. Persistência | `test_garantia3_persistencia.py`, `test_carga_e_restauracao.py` |
| 4. Regulamento | `test_garantia4_regulamento.py` |
| 5. Concorrência | `test_garantia5_concorrencia.py`, `test_concorrencia.py` |
| Cenários adversariais e fluxo completo | `test_auditoria.py`, `test_auditoria_gemini.py`, `test_api.py` |
