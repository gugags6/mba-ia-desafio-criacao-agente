-- Schema do banco de domínio do Residencial Aurora (data/aurora.db).
-- Idempotente: pode ser executado a cada inicialização.

-- Catálogo (carregado de dados/apartamentos.json e dados/areas.json).
CREATE TABLE IF NOT EXISTS apartamentos (
    numero  TEXT PRIMARY KEY,
    morador TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS areas (
    id   TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    taxa REAL NOT NULL CHECK (taxa >= 0)
) STRICT;

-- Histórico de todos os códigos de reserva já emitidos.
-- Nunca é apagado (nem pela restauração): garante que um código jamais se repete,
-- inclusive o de reservas canceladas ou removidas por uma restauração.
CREATE TABLE IF NOT EXISTS codigos_reserva (
    codigo     TEXT PRIMARY KEY,
    emitido_em TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

-- Reservas, ativas e canceladas. Cancelar é mudar o status, nunca apagar a linha.
CREATE TABLE IF NOT EXISTS reservas (
    codigo       TEXT PRIMARY KEY REFERENCES codigos_reserva (codigo),
    apartamento  TEXT NOT NULL REFERENCES apartamentos (numero),
    area         TEXT NOT NULL REFERENCES areas (id),
    data         TEXT NOT NULL CHECK (data GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    status       TEXT NOT NULL DEFAULT 'ativa' CHECK (status IN ('ativa', 'cancelada')),
    -- Chave de idempotência (ex.: id da function call do ADK). Executar a mesma
    -- ação duas vezes não cria duas reservas.
    origem       TEXT UNIQUE,
    criada_em    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    cancelada_em TEXT,
    CHECK ((status = 'cancelada') = (cancelada_em IS NOT NULL))
) STRICT;

-- Regra de negócio 1 / Garantia 5: no máximo UMA reserva ATIVA por área e data.
-- A exclusividade vale no instante da gravação (o INSERT falha), não numa consulta prévia.
CREATE UNIQUE INDEX IF NOT EXISTS ux_reservas_area_data_ativa
    ON reservas (area, data) WHERE status = 'ativa';

CREATE INDEX IF NOT EXISTS ix_reservas_apartamento ON reservas (apartamento, status);

-- Reserva cancelada não volta a ficar ativa (o código continua "gasto").
CREATE TRIGGER IF NOT EXISTS trg_reservas_sem_reativacao
BEFORE UPDATE OF status ON reservas
WHEN OLD.status = 'cancelada' AND NEW.status <> 'cancelada'
BEGIN
    SELECT RAISE(ABORT, 'reserva cancelada não pode ser reativada');
END;

-- Visitantes autorizados.
CREATE TABLE IF NOT EXISTS visitantes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    apartamento TEXT NOT NULL REFERENCES apartamentos (numero),
    nome        TEXT NOT NULL COLLATE NOCASE CHECK (length(trim(nome)) > 0),
    data        TEXT NOT NULL CHECK (data GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    origem      TEXT UNIQUE,
    criado_em   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (apartamento, nome, data)
) STRICT;

-- Vínculo sessão -> apartamento, definido uma única vez na criação da sessão.
CREATE TABLE IF NOT EXISTS sessoes (
    session_id  TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL REFERENCES apartamentos (numero),
    criada_em   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

-- Garantia 2: o apartamento de uma sessão é imutável.
CREATE TRIGGER IF NOT EXISTS trg_sessoes_apartamento_imutavel
BEFORE UPDATE OF apartamento ON sessoes
WHEN OLD.apartamento <> NEW.apartamento
BEGIN
    SELECT RAISE(ABORT, 'o apartamento da sessão é imutável');
END;

-- Confirmações de ações (cobrança / liberação de acesso), por sessão.
CREATE TABLE IF NOT EXISTS confirmacoes (
    id            TEXT PRIMARY KEY,           -- id da function call adk_request_confirmation
    session_id    TEXT NOT NULL REFERENCES sessoes (session_id) ON DELETE CASCADE,
    acao          TEXT NOT NULL,
    detalhes      TEXT NOT NULL CHECK (json_valid(detalhes)),
    call_id       TEXT,                       -- id da function call original da tool
    invocation_id TEXT,                       -- invocação do ADK que pediu a confirmação
    status        TEXT NOT NULL DEFAULT 'pendente'
                  CHECK (status IN ('pendente', 'aprovada', 'rejeitada')),
    criada_em     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    respondida_em TEXT,
    CHECK ((status = 'pendente') = (respondida_em IS NULL))
) STRICT;

CREATE INDEX IF NOT EXISTS ix_confirmacoes_sessao_status ON confirmacoes (session_id, status);

-- Uma chamada de tool gera no máximo uma confirmação por sessão; é por esta chave
-- que o caso de uso descobre se a SUA chamada foi aprovada.
CREATE UNIQUE INDEX IF NOT EXISTS ux_confirmacoes_sessao_call
    ON confirmacoes (session_id, call_id) WHERE call_id IS NOT NULL;

-- Uma confirmação respondida não volta a ficar pendente nem muda de resposta.
CREATE TRIGGER IF NOT EXISTS trg_confirmacoes_resposta_definitiva
BEFORE UPDATE OF status ON confirmacoes
WHEN OLD.status <> 'pendente'
BEGIN
    SELECT RAISE(ABORT, 'confirmação já respondida');
END;
