import { invoke } from '@tauri-apps/api/core';
import type { CrewBotAutomationApi } from '../components/CrewBotRoutines';

export interface CrewDomain {
  slug: string;
  name: string;
  repos: { name: string; path: string; remote: string | null }[];
}

export type CrewRoomIcon = 'rooms' | 'sparkles' | 'code' | 'book' | 'folder';
export type CrewHistoryAction = 'compact' | 'delete';

export interface CrewRoomSettings {
  planner_id: string | null;
  coordinator_routing: boolean;
  coordinator_review_required: boolean;
  coordinator_tests_optional: boolean;
  routing_revision: number;
  title: string;
  instructions: string;
  icon: CrewRoomIcon;
  default_repo: string;
  memory_enabled: boolean;
  memories: string[];
}

export interface CrewRoom {
  id: string;
  name: string;
  zion_domain: string;
  settings: Partial<CrewRoomSettings> & {
    read_only?: boolean; area?: string | null; bot_ids?: string[];
    bot_publications?: Record<string, {
      revision: number;
      include_instructions: boolean;
      profile: Pick<CrewAgent, 'name' | 'handle' | 'provider'> &
        Partial<Pick<CrewBotProfile, 'title' | 'description' | 'avatar' | 'color' | 'instructions' | 'neo_identity'>> & { alias: string };
    }>;
  };
}

export interface CrewAgent {
  id: string;
  handle: string;
  name: string;
  provider: string;
  enabled: boolean;
  spec: {
    permission_profile: 'writer' | 'reviewer' | 'readonly';
    chat_instructions?: string;
    chat_provider?: CrewBotProvider;
    profile?: Partial<CrewBotProfile>;
    profile_revision?: number;
    access?: CrewBotAccess;
  };
}

export type CrewBotAvatar = 'bot' | Exclude<CrewRoomIcon, 'rooms'>;
export type CrewBotColor = 'green' | 'blue' | 'violet' | 'amber';
export type CrewBotProvider = CrewPanelProvider | 'neo';

export function crewChatProvider(agent: CrewAgent) {
  return agent.spec.chat_provider ?? agent.provider;
}

/**
 * O bot responde como o próprio Neo. Só vale com o cérebro do Neo; sem o ajuste, só o bot do Neo (handle `neo`) é o Neo.
 * Mesma regra de neo-core/core/crew/bot_identity.py:neo_identity.
 */
export function crewNeoIdentity(handle: string | undefined, provider: string, profile?: Partial<CrewBotProfile>) {
  return provider === 'neo' && (profile?.neo_identity ?? handle === 'neo');
}

/** Aparência do avatar: o N do Neo, o tom de um bot padrão ou a inicial do nome. */
export type CrewAvatarKind = 'neo' | 'claude' | 'codex' | 'bot';

/** O avatar segue a identidade do bot, nunca o cérebro escolhido. */
export function crewAvatarKindOf(handle: string | undefined, provider: string, profile?: Partial<CrewBotProfile>): CrewAvatarKind {
  if (crewNeoIdentity(handle, provider, profile)) return 'neo';
  return handle === 'claude' || handle === 'codex' ? handle : 'bot';
}

export function crewAvatarKind(agent: CrewAgent) {
  return crewAvatarKindOf(agent.handle, crewChatProvider(agent), agent.spec.profile);
}

/** Para quem respondeu sem um bot conhecido (pedidos antigos e a própria Oficina). */
export function crewProviderAvatar(provider: string): CrewAvatarKind {
  return provider === 'neo' || provider === 'claude' || provider === 'codex' ? provider : 'bot';
}

export const CREW_BOT_PROVIDER_LABEL: Record<CrewBotProvider, string> = {
  claude: 'Claude Code', codex: 'Codex', neo: 'Neo',
};

export interface CrewModelChoice {
  provider: string;
  model: string;
  effort: string | null;
}

export interface CrewBotModels {
  primary: CrewModelChoice | null;
  reserves: CrewModelChoice[];
  policy: 'inherit' | 'off' | 'ask' | 'automatic';
}

export interface CrewReplyModel extends CrewModelChoice {
  reserve: boolean;
}

export interface CrewBotModelOptions {
  choices: Array<Pick<CrewModelChoice, 'provider' | 'model'> & { label: string; efforts: string[] }>;
  default: Pick<CrewModelChoice, 'provider' | 'model'> | null;
}

export type CrewBotSourceKind = 'file' | 'table';
export interface CrewBotAccess {
  memory_policy: 'inherit' | 'off' | 'bot' | 'room';
  memories: { id: string; text: string; room_id: string | null }[];
  sources: { kind: CrewBotSourceKind; id: string; room_id: string | null }[];
  allow_zion: boolean;
  allow_repo: boolean;
}

export type CrewCapabilityState = 'available' | 'off' | 'unavailable';

export interface CrewBotCapabilities {
  skills: { name: string; version?: string; origin: string; state: CrewCapabilityState }[];
  tools: { name: string; scope: string; state: CrewCapabilityState }[];
  zion_tools: CrewBotCapabilities['tools'];
  domain: string | null;
  allow_repo: boolean;
  uses_catalog_skills?: boolean;
}

export interface CrewCatalogSkill {
  source_url: string;
  name: string;
  description: string;
  repository?: string;
  stars?: number | null;
  updated_at?: number | null;
  language?: string | null;
  bot_count?: number;
}

export interface CrewInstalledSkill extends CrewCatalogSkill {
  id: string;
}

export interface CrewSkillCatalog {
  skills: CrewCatalogSkill[];
  page: number;
  has_next: boolean;
}

export interface CrewSkillCatalogHome {
  popular: CrewCatalogSkill[];
  most_installed: CrewCatalogSkill[];
  popular_error?: string;
}

export interface CrewBotSourceOptions {
  sources: { kind: CrewBotSourceKind; id: string; name: string; origin: string }[];
  capabilities: Record<string, { available: boolean; reason: string }>;
  limits: { memories: number; sources: number; instructions?: number };
}

export interface CrewBotProfile {
  title: string;
  description: string;
  instructions: string;
  avatar: CrewBotAvatar | null;
  avatar_file_id?: string | null;
  color: CrewBotColor | null;
  models?: CrewBotModels | null;
  /** Com o cérebro do Neo: true responde como o próprio Neo; false só usa o modelo. Sem valor, vale o padrão do bot. */
  neo_identity?: boolean | null;
  access?: CrewBotAccess;
}

export interface CrewAccount {
  provider: string;
  label: string;
  usage?: { used_pct: number | null; hold_until: string | null };
}

export interface CrewAgentProbe {
  provider: string;
  version: string | null;
  status: 'ready' | 'needs_login' | 'offline';
}

export const CREW_PROVIDERS_CHANGED = 'neo:crew-providers-changed';

export type CrewRecipe = "solo" | "build_review" | "plan_phase" | "resume" | "panel";

export interface CrewThread {
  id: string;
  title: string;
  is_default: boolean;
  in_progress?: boolean;
  last_reply_at?: string | null;
}

export interface CrewDirectConversation {
  id: string;
  bot_id: string;
  context_id: string | null;
  context_name: string | null;
  title: string;
  is_default: boolean;
  available: boolean;
  created_at: string;
  last_activity_at: string;
  last_reply_at: string | null;
  in_progress: boolean;
}

// PostgreSQL timestamps can differ within a millisecond.
export function crewReplyIsLater(at: string, previous: string) {
  const elapsed = Date.parse(at) - Date.parse(previous);
  const fraction = (value: string) => (value.match(/\.(\d+)/)?.[1] ?? '').padEnd(6, '0');
  return elapsed > 0 || (elapsed === 0 && fraction(at) > fraction(previous));
}

export interface CrewThreadNotice {
  seq: number;
  root_id: string;
  body: string;
  created_at: string;
  author_id?: string | null;
  author_name?: string | null;
  from_owner?: boolean;
  standalone?: boolean;
  bot_message?: boolean;
}

export interface CrewQuote {
  name: string;
  text: string;
}

export interface CrewMessageRef extends CrewQuote {
  id: string;
  agentId?: string;
}

export interface CrewTask {
  id: string;
  title: string;
  owner_agent_id: string;
  requested_repo?: string | null;
  room_message?: boolean;
  reply_to?: string;
  reply_preview?: CrewQuote;
  aside_of?: string;
  aside_promoted_at?: string | null;
  finished_at?: string | null;
  relay?: { from: string; to: string } | null;
  recipe: CrewRecipe | 'consultation' | 'planejador';
  status: string;
  request: string;
  revision: number;
  created_at: string;
}

export interface CrewDetailsStep {
  id: string;
  title: string;
  status: string;
  bot_id: string | null;
  attempt: number | null;
  repeated: boolean;
  evidence: {
    head: string | null; tests_passed: number | null; test_failed: number | null; verdict: string | null;
  } | null;
  reason: string | null;
  prompt: { template: string; version: string; inputs: Record<string, string> } | null;
}

export interface CrewWorkDetails {
  id: string;
  title: string;
  status: string;
  owner_id: string;
  stage_id: string | null;
  objective: string;
  ticket: string | null;
  domain: string;
  block: string | null;
  steps: CrewDetailsStep[];
  references: { id: string | null; label: string; checkpoint: string | null; required: boolean }[];
}

export interface CrewWorkRecord {
  id: string;
  title: string | null;
  status: string | null;
  body: string | null;
  checkpoint?: { at: string | null; goal: string | null; done: string[]; verify: string[] } | null;
}

export type CrewPanelProvider = 'claude' | 'codex';

export interface CrewPlannerPoint {
  efeito: 'avisar' | 'aguardar' | 'encerrar';
  momento: 'antes' | 'depois';
  condicao: string;
  alcance: 'trabalho' | 'ramo';
  trigger: { kind: 'marco' | 'efeito'; id: string } | null;
}

export interface CrewPlannerWork extends CrewTask {
  stage_id: string | null;
  workspace?: CrewPinnedWorkspace | null;
  agreement_version: number;
  agreement: {
    saida: string;
    pergunta: string;
    operacoes_liberadas: string[];
    repo_leitura: { valor: string | null };
    carta?: { valor: CrewStageCarta };
    correcao?: { ticket: string | null; review: boolean; tests_optional: boolean };
    retornos: CrewPlannerPoint[];
    autorizacoes?: [string, string, string][];
    revogacoes?: { itens: [string, string, string][]; em: string }[];
  };
  graph: { nodes: {
    key: string; executor: string; operation: string; depends_on: string[];
    output: string; evidence: string;
  }[] } | null;
  graph_revision?: number;
  next_return: {
    estado?: 'executando' | 'espera' | 'pendencia' | 'aguardando_aprovacao' | 'implementacao_pendente' | 'entregue'
      | 'cancelando' | 'cancelado';
    mensagem?: string; causa?: string; hash?: string; pergunta?: string; pendencias?: string[]; efeitos?: string[];
    fase?: 'implementacao';
    migration_binding?: string;
  } | null;
}

/** Execução do grafo do Planejador (P4): nós, marcos, gravações e se a escrita está liberada. */
/** Pendência da raiz (P6): conta do Cofre, pausa antes de um efeito ou acordo vencido. Nunca carrega segredo. */
export interface CrewPlannerPending {
  id: string; causa: 'credencial' | 'pausa' | 'acordo_expirado'; alvo: string;
  status: 'aberta' | 'resolvida' | 'recusada' | 'expirada' | 'cancelada';
  version: number; nos: string[]; prazo: string; mensagem?: string; servico?: string; permissao?: string;
  acao_segura?: string; acao?: { tipo: 'cofre' | 'liberar' | 'renovar'; conexao?: string };
  verificacao: { estado?: 'ok' | 'pendente' | 'espera'; detalhe?: string; verificado?: string };
  decisoes: ('verificar' | 'recusar' | 'liberar' | 'renovar')[];
}

export interface CrewQuotaWait {
  provider: string;
  ate: string;
}

export interface CrewPlannerRun {
  nodes: { key: string; status: 'pendente' | 'na_fila' | 'gravado' | 'recusado' | 'falhou' | 'descartado'
    | 'aguardando' | 'incompleto';
    attempts: number; volta: number; motivo: string | null; cota?: CrewQuotaWait | null }[];
  implementacao?: {
    step: 'build' | 'verify' | 'review' | 'correct'; status: string; repo: string; reason?: string | null;
    task_id: string; revision: number; deliveries?: CrewRepoDelivery[] | null; integration?: CrewIntegration | null;
    source_assignment?: string | null;
    quota: CrewQuotaWait | null; base_sha: string; head_sha: string | null; branch: string | null; worktree: string | null;
    tests: { estado?: 'sem_suite'; passed?: number; commands?: string[]; failed_command?: number; exit_code?: number;
      command?: string; diagnostic?: string; stderr?: string } | null;
    review: { verdict: 'approve' | 'changes_requested'; criteria?: Record<string, string>; changes: string[] } | null;
    zion?: { ticket: string; implementacao: string | null; checkpoint: string | null } | null;
  } | null;
  plan: { revision: number; hash: string; ready: boolean; proposta: string | null; aprovado: boolean;
    achados_abertos: number; bloqueantes: number } | null;
  events: { kind: 'marco' | 'aviso' | 'pendencia' | 'entrega'; key: string; payload: Record<string, unknown>;
    at: string }[];
  records: { id: string; revision: number; content_hash: string;
    status: 'pendente' | 'gravado' | 'falhou' | 'divergente' | 'cancelado'; requested_by?: string;
    destinos: { repo: { name: string } | null; path: string | null; zion: boolean };
    result: { problemas?: string[]; erro?: string; motivo?: string; zion?: { plan?: string } } | null }[];
  escrita_liberada: boolean;
  pendencias?: CrewPlannerPending[];
  autorizacoes?: { id: string; acao: string; alvo: string; origem: 'pedido' | 'dono';
    status: 'ativa' | 'usada' | 'revogada' | 'expirada'; vence: string; motivo: string | null }[];
  acordo_vence?: string | null;
}

export type CrewPlannerTarget = { root: string; revision: number };

export interface CrewActivityEvent {
  seq: number;
  type: string;
  at?: string;
  payload?: { id?: string; kind?: string; title?: string; status?: string; output?: string; text?: string; integration?: string };
}

export interface CrewActivityRun {
  id: string;
  task_id: string;
  agent_id?: string | null;
  name: string;
  provider: string;
  attempt: number;
  status: string;
  started_at: string | null;
  ended_at: string | null;
  events: CrewActivityEvent[];
}

export interface CrewPanelRun {
  status: string;
  stop_requested: boolean | null;
  summary: string | null;
  summary_id?: string;
  summary_author_name?: string;
  model?: CrewReplyModel | null;
  reply_author?: { id?: string; name: string; provider: 'neo' | CrewPanelProvider };
  forwarded_request?: string | null;
  consultation?: {
    agent: string;
    agent_id?: string;
    provider: 'neo' | CrewPanelProvider;
    status: string;
    answer: string | null;
    reason: string | null;
    model?: CrewReplyModel | null;
  } | null;
  reason?: string | null;
  activity?: CrewActivityRun[];
  workspace?: { resource_id: string; alias: string; sha: string }[];
  folder_reads?: CrewFolderRead[];
  answers: {
    child_id?: string;
    agent_id?: string;
    name?: string;
    provider: 'neo' | CrewPanelProvider;
    status: string;
    answer: string | null;
    answered_at?: string | null;
    reason: string | null;
    model?: CrewReplyModel | null;
    quota?: {
      kind: 'threshold' | 'exhausted';
      used_pct: number | null;
      threshold_pct: number;
      hold_until: string | null;
      estimated: boolean;
      auto_resume: boolean;
      recheck_at: string | null;
      can_retry: boolean;
    };
  }[];
}

export interface CrewWorkspaceResource {
  id: string;
  kind: 'git_repo' | 'live_folder';
  name: string;
}

export interface CrewWorkspaceLink extends Omit<CrewWorkspaceResource, 'id'> {
  resource_id: string;
  alias: string;
  pre_selecionado: boolean;
  revision: number;
  available: boolean;
  sha: string | null;
  reader_ids: string[];
}

export interface CrewWorkspace {
  host: 'online' | 'offline' | 'unsupported';
  workspace_multi_root: boolean;
  workspace_multi_edit?: boolean;
  providers: CrewPanelProvider[];
  live_folders: boolean;
  live_folder_providers?: CrewPanelProvider[];
  chat_repo_limit: number;
  links: CrewWorkspaceLink[];
  resources: CrewWorkspaceResource[];
  candidates: { id: string; name: string; pre_selecionado: boolean }[];
}

export interface CrewTaskWorkspace {
  edit: string;
  edit_more?: string[];
  read: string[];
}

export interface CrewFolderRead {
  id: string;
  resource_id: string;
  alias: string;
  path: string;
  sha256: string;
  mtime: string;
  read_at: string;
  bot: string;
}

interface CrewPinnedRepo {
  resource_id: string;
  alias: string;
  sha: string;
}

export interface CrewPinnedWorkspace {
  edit: CrewPinnedRepo;
  edit_more?: CrewPinnedRepo[];
  edit_targets?: string[];
  composition_checks?: { suite_sha: string; count: number };
  read: CrewPinnedRepo[];
}

export interface CrewRepoDelivery {
  resource_id: string;
  alias: string;
  base_sha: string;
  head_sha: string;
  target: string;
}

export interface CrewIntegration {
  state: 'pending' | 'partial' | 'integrated';
  integrated: Record<string, string>;
  errors: Record<string, string>;
}

export interface CrewRun {
  id: string;
  status: string;
  stop_requested: boolean;
  last_seq: number;
  attempt: number;
  zion_session_id: string | null;
  activity?: CrewActivityRun[];
  workspace?: CrewPinnedWorkspace | null;
  events: { seq: number; type: string; attempt: number }[];
  result: {
    reason?: string;
    workspace_stale?: boolean;
    head_sha?: string;
    source_assignment?: string;
    answer?: string;
    reply?: string;
    review?: { verdict: 'approve' | 'changes_requested'; changes: string[]; zion_session_id?: string };
    merged_sha?: string;
    deliveries?: CrewRepoDelivery[];
    composition_test?: { passed: number };
    integration?: CrewIntegration;
  } | null;
}

export interface CrewAction {
  id: string;
  task_id: string;
  title: string;
  revision: number;
  kind: 'permission' | 'question' | 'plan_approval';
  message: string;
  deadline: string;
  fields: {
    id: string;
    label: string;
    description?: string | null;
    choices: string[] | null;
    choice_descriptions?: (string | null)[] | null;
    multiple: boolean;
    boolean: boolean;
    required?: boolean;
    companion_of?: string | null;
  }[];
  repo?: string;
  fingerprint?: string;
}

export type CrewAnswer = Record<string, number | number[] | string | boolean>;

export interface CrewReview {
  fingerprint: string;
  base_sha: string;
  delegation?: boolean;
  workspace?: CrewPinnedWorkspace;
}

export interface ZionEntry {
  id: string;
  title: string;
  status: string;
  progress?: string;
  current_phase?: { key: string; title: string; status: string } | null;
}

export interface CrewPanel {
  plan: ZionEntry[];
  failure: ZionEntry[];
  session: ZionEntry[];
}

export type CrewStageStatus = 'carta' | 'em_curso' | 'bloqueada' | 'aguardando_aprovacao' | 'aprovada' | 'cancelada';
export type CrewStageRefusal = 'falso_positivo' | 'risco_aceito' | 'duplicata' | 'fora_do_escopo';

export interface CrewStageCarta {
  objetivo: string;
  conceitos: { termo: string; definicao: string }[];
  regras: string[];
  exclusoes: string[];
  criterios: { id: string; texto: string; verificacao: string }[];
  duvidas: string[];
}

export interface CrewStageItem {
  id: string;
  kind: 'proposta' | 'replica' | 'achado' | 'resposta' | 'conferencia' | 'parecer';
  author_bot_id: string | null;
  step: string;
  born_in_revision: number;
  body: string;
  padrao: string | null;
  alvo: string | null;
  gravidade: 'bloqueante' | 'alta' | 'media' | 'baixa' | null;
  evidencia: string | null;
  criterio: string | null;
  responde_a: string | null;
  status: 'aberto' | 'respondido' | 'aceito' | 'recusado';
  motivo_recusa: CrewStageRefusal | null;
  resolved_in_revision: number | null;
  prova: Record<string, unknown> | null;
  version: number;
}

export interface CrewStage {
  root_id?: string | null;
  id: string;
  room_id: string;
  title: string;
  status: CrewStageStatus;
  blocked_reason: string | null;
  revision: number;
  revision_hash: string;
  carta_hash: string | null;
  papeis: Record<string, string>;
  version: number;
  updated_at: string;
}

export type CrewStageStepKey = 'E0' | 'E1' | 'E2' | 'E3' | 'E4' | 'E5';
export type CrewStageRoleStatus = 'pendente' | 'na_fila' | 'rodando' | 'gravado' | 'recusado' | 'falhou' | 'descartado' | 'prazo';

export interface CrewStageStep {
  step: CrewStageStepKey;
  label: string;
  available: boolean;
  reason: string | null;
  pending: string[];
  running?: string[];
  roles: { papel: string; label: string; bot_id: string; status: CrewStageRoleStatus; reason?: string | null }[];
}

export interface CrewStageDetails extends CrewStage {
  current: { revision: number; hash: string; carta: CrewStageCarta; proposta: string; created_at: string };
  items: CrewStageItem[];
  approvals: { id: string; kind: 'carta' | 'final'; revision: number; revision_hash: string; approved_at: string;
    decisoes: { aceitos?: string[]; riscos_aceitos?: string[]; falsos_positivos?: string[] } }[];
  blockers: { code: string; message: string; ref?: string }[];
  carta_desde: number | null;
  steps: CrewStageStep[];
}

export interface CrewStageDiff { from: number; to: number; carta: string; proposta: string }

function request<T>(operation: string, roomId?: string, body?: unknown) {
  return invoke<T>('crew_request', { operation, roomId: roomId ?? null, body: body ?? null });
}

function taskRequest<T>(operation: string, taskId: string, body?: unknown) {
  return invoke<T>('crew_request', { operation, taskId, body: body ?? null });
}

function botRequest<T>(operation: string, botId: string, id?: string, body?: unknown) {
  return invoke<T>('crew_request', { operation, taskId: botId, roomId: id ?? null, body: body ?? null });
}

export const crewBotAutomation: CrewBotAutomationApi = {
  routines: (botId) => botRequest('bot_routines', botId),
  createRoutine: (botId, data) => botRequest('create_routine', botId, undefined, data),
  editRoutine: (botId, id, data) => botRequest('edit_routine', botId, id, data),
  deleteRoutine: (botId, id) => botRequest('delete_routine', botId, id),
  routineHistory: (botId, id) => botRequest('routine_history', botId, id),
  publications: (botId) => botRequest('bot_publications', botId),
  publishBot: (botId, roomId, data) => botRequest('publish_bot', botId, roomId, data),
  revokeBot: (botId, roomId) => botRequest('revoke_bot', botId, roomId),
};

export const crew = {
  status: () => request<{ enabled: boolean }>('status'),
  domains: () => request<{ domains: CrewDomain[] }>('domains'),
  rooms: () => request<{ rooms: CrewRoom[] }>('rooms'),
  agents: () => request<{ agents: CrewAgent[] }>('agents'),
  createBot: (profile: CrewBotProfile & { name: string; provider: CrewBotProvider }) =>
    request<CrewAgent>('create_bot', undefined, profile),
  editBot: (bot: CrewAgent, profile: CrewBotProfile & { name: string; provider?: CrewBotProvider }) =>
    taskRequest<CrewAgent>('edit_bot', bot.id, { ...profile, revision: bot.spec.profile_revision ?? 0 }),
  botAvatar: (botId: string, file: string) => taskRequest<{ image: string }>('bot_avatar', botId, { file }),
  botModelOptions: (provider: CrewBotProvider) => request<CrewBotModelOptions>('bot_model_options', undefined, { provider }),
  botAccessSources: () => request<CrewBotSourceOptions>('bot_access_sources'),
  botFullAccess: (botId: string, provider: CrewPanelProvider) =>
    taskRequest<boolean>('bot_full_access', botId, { provider }),
  setBotFullAccess: (botId: string, provider: CrewPanelProvider, enabled: boolean) =>
    taskRequest<boolean>('set_bot_full_access', botId, { provider, enabled }),
  setPermissionProfile: (bot: CrewAgent, profile: 'readonly' | 'writer') =>
    taskRequest<CrewAgent>('set_permission_profile', bot.id, { profile, revision: bot.spec.profile_revision ?? 0 }),
  botWorkspaceAccess: (botId: string, roomId: string) => botRequest<{
    profile: CrewAgent['spec']['permission_profile']; host: CrewWorkspace['host'];
    resources: (Pick<CrewWorkspaceLink, 'resource_id' | 'alias' | 'kind' | 'available' | 'pre_selecionado'>
      & { mode: 'read' | 'read_or_edit' })[];
  }>('bot_workspace_access', botId, roomId),
  botCapabilities: (botId: string, roomId?: string) =>
    botRequest<CrewBotCapabilities>('bot_capabilities', botId, roomId),
  botSkills: (botId: string) => botRequest<{ skills: CrewInstalledSkill[] }>('bot_skills', botId),
  searchBotSkills: (botId: string, query: string, page: number) =>
    botRequest<CrewSkillCatalog>('bot_skill_catalog', botId, undefined, { query, page }),
  botSkillCatalogHome: (botId: string) =>
    botRequest<CrewSkillCatalogHome>('bot_skill_catalog_home', botId),
  installBotSkill: (botId: string, sourceUrl: string) =>
    botRequest<{ skills: CrewInstalledSkill[] }>('install_bot_skill', botId, undefined, { source_url: sourceUrl }),
  removeBotSkill: (botId: string, id: string) =>
    botRequest<{ skills: CrewInstalledSkill[] }>('remove_bot_skill', botId, id),
  inbox: () => request<{ enabled: boolean; items: CrewAction[] }>('inbox'),
  decide: (id: string, revision: number, decision: 'allow' | 'deny', values: CrewAnswer) =>
    taskRequest('decide', id, { revision, decision, values }),
  accounts: () => request<{ accounts: CrewAccount[] }>('accounts'),
  probe: (repoPaths: string[]) =>
    invoke<{ agents: CrewAgentProbe[]; git_roots: string[] }>('crew_probe', { repoPaths }),
  sync: (gitDomains: string[]) =>
    request<{ rooms: CrewRoom[] }>('sync_rooms', undefined, { git_domains: gitDomains }),
  createRoom: (domain: string) => request<CrewRoom>('create_room', undefined, { domain }),
  saveRoom: (roomId: string, settings: Partial<CrewRoomSettings & { name: string; bots: string[] }>) =>
    request<CrewRoom>('room_settings', roomId, settings),
  threads: (roomId: string) => request<{ threads: CrewThread[] }>('threads', roomId),
  createThread: (roomId: string, title: string) => request<CrewThread>('create_thread', roomId, { title }),
  renameThread: (roomId: string, threadId: string, title: string) =>
    invoke<CrewThread>('crew_request', { operation: 'rename_thread', roomId, taskId: threadId, body: { title } }),
  threadNotices: (roomId: string, threadId: string) =>
    invoke<{ notices: CrewThreadNotice[] }>('crew_request', { operation: 'thread_notices', roomId, taskId: threadId }),
  asides: (roomId: string, threadId: string) => request<{ asides: CrewTask[] }>('asides', roomId, { thread_id: threadId }),
  promoteAside: (roomId: string, threadId: string, taskId: string) =>
    invoke<{ id: string; aside_promoted_at: string }>('crew_request', {
      operation: 'promote_aside', roomId, taskId, body: { thread_id: threadId },
    }),
  changeRoomHistory: (roomId: string, threadId: string, action: CrewHistoryAction) =>
    request<CrewRoom | { id: string; room_id: string }>('room_history', roomId, { action, thread_id: threadId }),
  panel: (roomId: string) => request<CrewPanel>('panel', roomId),
  stages: (roomId: string, threadId: string) => request<{ stages: CrewStage[] }>('stages', roomId, { thread_id: threadId }),
  createStage: (roomId: string, threadId: string, body: {
    title: string; carta: Partial<CrewStageCarta> & { objetivo: string }; papeis?: Record<string, string>;
  }) => request<CrewStageDetails>('create_stage', roomId, { ...body, thread_id: threadId }),
  stage: (stageId: string) => taskRequest<CrewStageDetails>('stage', stageId),
  reviseStage: (stageId: string, baseRevision: number, change: { proposta?: string; carta?: CrewStageCarta }) =>
    taskRequest<CrewStageDetails>('stage_revise', stageId, { base_revision: baseRevision, ...change }),
  approveCarta: (stageId: string, revisionHash: string) =>
    taskRequest<CrewStageDetails>('stage_carta_approve', stageId, { revision_hash: revisionHash }),
  approveStage: (stageId: string, revisionHash: string) =>
    taskRequest<CrewStageDetails>('stage_approve', stageId, { revision_hash: revisionHash }),
  cancelStage: (stageId: string, version: number) => taskRequest<CrewStageDetails>('stage_cancel', stageId, { version }),
  unblockStage: (stageId: string, version: number) => taskRequest<CrewStageDetails>('stage_unblock', stageId, { version }),
  runStageStep: (stageId: string, step: CrewStageStepKey, submissionId: string, repo: string | null) =>
    taskRequest<CrewStageDetails>('stage_step', stageId, { step, submission_id: submissionId, repo }),
  stageDiff: (stageId: string, from: number, to: number) => taskRequest<CrewStageDiff>('stage_diff', stageId, { from, to }),
  decideStageItem: (stageId: string, item: CrewStageItem, status: 'aceito' | 'recusado', motivo?: CrewStageRefusal) =>
    invoke<CrewStageDetails>('crew_request', { operation: 'stage_item', taskId: stageId, roomId: item.id,
      body: { version: item.version, status, motivo_recusa: motivo ?? null } }),
  phase: (roomId: string, planId: string, phaseKey: string) => request<{
    plan: string; phase: string; title: string; status: string;
    task: { title: string; lease: { session: string; until: string } | null } | null;
  }>('plan_phase', roomId, { plan: planId, phase: phaseKey }),
  resumeDetails: (roomId: string, sessionId: string) => request<{
    id: string; provider: string; task: string | null; plan: string | null; phase: string | null;
  }>('resume_details', roomId, { session: sessionId }),
  tasks: (roomId: string | undefined, bot?: string, threadId?: string) => roomId
    ? request<{ tasks: CrewTask[] }>('tasks', roomId, { bot, thread_id: threadId })
    : request<{ tasks: CrewTask[] }>('direct_tasks', undefined, { bot }),
  directConversations: () =>
    request<{ conversations: CrewDirectConversation[]; account_id: string }>('direct_conversations'),
  createDirectConversation: (botId: string, contextId: string | null) =>
    request<CrewDirectConversation>('create_direct_conversation', undefined, { bot_id: botId, context_id: contextId }),
  renameDirectConversation: (id: string, title: string) =>
    taskRequest<{ id: string; title: string }>('rename_direct_conversation', id, { title }),
  directConversationTasks: (id: string) =>
    taskRequest<{ tasks: CrewTask[] }>('direct_conversation_tasks', id),
  sendDirectConversation: (id: string, request: string, submissionId: string, repo: string | null) =>
    taskRequest<CrewTask>('send_direct_conversation', id, { request, submission_id: submissionId, repo }),
  taskDetails: (taskId: string, threadId: string) =>
    taskRequest<CrewWorkDetails>('task_details', taskId, { thread_id: threadId }),
  taskZionRecord: (taskId: string, threadId: string, record: string) =>
    taskRequest<CrewWorkRecord>('task_details_zion', taskId, { thread_id: threadId, record }),
  execution: (taskId: string) => taskRequest<{ revision: number; assignment: CrewRun | null; panel?: CrewPanelRun; planner?: CrewPlannerWork;
    planner_run?: CrewPlannerRun; author?: { name: string; provider: string } }>('execution', taskId),
  preview: (taskId: string, revision: number, repo: string | undefined, workspace?: CrewTaskWorkspace) =>
    taskRequest<CrewReview>('preview', taskId, { revision, repo, workspace }),
  approve: (taskId: string, revision: number, repo: string | undefined, fingerprint: string, workspace?: CrewTaskWorkspace) =>
    taskRequest<{ id: string; status: string }>('approve', taskId, { revision, repo, fingerprint, workspace }),
  reviewWorkspace: (taskId: string, revision: number) =>
    taskRequest<{ revision: number }>('review_workspace', taskId, { revision }),
  savePlannerWorkspace: (work: CrewPlannerWork, selection: CrewTaskWorkspace) =>
    taskRequest<CrewPlannerWork>('planner_workspace', work.id, { revision: work.revision, ...selection }),
  rereadFolder: (taskId: string, receipt: string) =>
    taskRequest<Omit<CrewFolderRead, 'bot'> & { text: string }>('reread', taskId, { receipt }),
  merge: (taskId: string, revision: number, headSha: string) =>
    taskRequest<{ merged_sha: string }>('merge', taskId, { revision, head_sha: headSha }),
  integrateWorkspace: (taskId: string, revision: number, deliveries: CrewRepoDelivery[]) =>
    taskRequest<{ integration: CrewIntegration }>('merge', taskId, {
      revision, head_sha: deliveries[0].head_sha,
      heads: Object.fromEntries(deliveries.map((item) => [item.resource_id, item.head_sha])),
    }),
  stop: (taskId: string, revision: number) => taskRequest('stop', taskId, { revision }),
  setQuotaResume: (taskId: string, revision: number, childId: string, autoResume: boolean, retryNow: boolean) =>
    taskRequest<CrewPanelRun>('quota_resume', taskId, {
      revision, child_id: childId, auto_resume: autoResume, retry_now: retryNow,
    }),
  answerPending: (taskId: string, pending: CrewPlannerPending, decision: CrewPlannerPending['decisoes'][number],
    submissionId: string) => taskRequest<{ planner: CrewPlannerWork; planner_run: CrewPlannerRun }>(
    'planner_pending', taskId, { decision, pending_id: pending.id, version: pending.version, submission_id: submissionId }),
  local: (operation: 'diff' | 'workspace' | 'history' | 'terminal', assignmentId: string) =>
    invoke<string>('crew_local_task', { operation, assignmentId }),
  workspace: (roomId: string) => request<CrewWorkspace>('room_workspace', roomId),
  linkWorkspace: (roomId: string, body: {
    resource_id: string; alias: string; pre_selecionado: boolean; candidate_id?: string;
  }) => request<CrewWorkspaceLink>('link_workspace', roomId, body),
  chooseWorkspaceFolder: () => request<{ id: string; name: string } | null>('pick_workspace_folder'),
  linkLiveFolder: (roomId: string, body: { resource_id: string; name: string; alias: string; reader_ids: string[] }) =>
    request<CrewWorkspaceLink>('link_live_folder', roomId, body),
  editWorkspaceLink: (roomId: string, id: string, body: {
    alias: string; pre_selecionado: boolean; revision: number; reader_ids?: string[];
  }) => botRequest('edit_workspace_link', id, roomId, body),
  removeWorkspaceLink: (roomId: string, id: string, revision: number) =>
    botRequest('remove_workspace_link', id, roomId, { revision }),
  startPanel: (roomId: string, agents: CrewPanelProvider[], text: string, submissionId: string, repo: string | null,
    threadId: string, workspace?: string[]) =>
    request<CrewTask>('start_panel', roomId, {
      agents, request: text, submission_id: submissionId, repo, thread_id: threadId, workspace,
    }),
  sendChat: (roomId: string | undefined, text: string, submissionId: string, targets: string[] | null,
    bot: string | null, repo: string | null,
    scope?: { thread_id: string; reply_to?: string; aside_of?: string }, work?: CrewPlannerTarget,
    workspace?: string[], live_folders?: string[]) => request<CrewTask & { command_notices?: CrewThreadNotice[] }>(roomId ? 'send_chat' : 'direct_chat', roomId, {
      targets, bot, repo, request: text, submission_id: submissionId, ...scope, workspace, live_folders,
      ...(work && { planner_root: work.root, planner_revision: work.revision }),
    }),
  propose: (roomId: string, agentId: string, text: string, submissionId: string, recipe: CrewRecipe, threadId: string,
    target?: { plan: string; phase: string } | { session: string }) =>
    request<CrewTask>('propose', roomId, {
      agent_id: agentId, request: text, submission_id: submissionId, recipe, thread_id: threadId, ...target,
    }),
};
