import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { channelError } from '../lib/channels';
import { crew, type CrewAgent, type CrewRoom, type CrewRoomSettings } from '../lib/crew';

type RoomEdits = Partial<Omit<CrewRoomSettings, 'routing_revision'> & { name: string; bots: string[] }>;
type RoomField = keyof RoomEdits;

const AUTOSAVE_DELAY_MS = 700;
const ROUTING_FIELDS = ['bots', 'planner_id', 'coordinator_routing', 'coordinator_review_required', 'coordinator_tests_optional'] as const;

function hasRoutingChanges(edits: RoomEdits) {
  return ROUTING_FIELDS.some((field) => field in edits);
}

function roomValues(room: CrewRoom, roster: CrewAgent[]): Required<RoomEdits> {
  const settings = room.settings;
  return {
    name: room.name, title: settings.title ?? '', instructions: settings.instructions ?? '',
    icon: settings.icon ?? 'rooms', default_repo: settings.default_repo ?? '',
    memory_enabled: !!settings.memory_enabled, memories: settings.memories ?? [],
    planner_id: settings.planner_id ?? null, coordinator_routing: !!settings.coordinator_routing,
    coordinator_review_required: !!settings.coordinator_review_required,
    coordinator_tests_optional: !!settings.coordinator_tests_optional, bots: roster.map(({ id }) => id),
  };
}

function sameValue(field: RoomField, before: RoomEdits[RoomField], after: RoomEdits[RoomField]) {
  if (Array.isArray(before) && Array.isArray(after)) {
    return before.length === after.length && (field === 'bots'
      ? before.every((value) => after.includes(value))
      : before.every((value, index) => after[index] === value));
  }
  return before === after;
}

function prepareEdits(room: CrewRoom, roster: CrewAgent[], edits: RoomEdits) {
  const baseline = roomValues(room, roster);
  const patch = { ...edits };
  if (patch.name !== undefined) patch.name = patch.name.trim();
  if (patch.title !== undefined) patch.title = patch.title.trim();
  if (patch.instructions !== undefined) patch.instructions = patch.instructions.trim();
  const invalidName = patch.name === '';
  if (invalidName) delete patch.name;
  for (const field of Object.keys(patch) as RoomField[]) {
    if (sameValue(field, baseline[field], patch[field])) delete patch[field];
  }
  return { patch, invalidName };
}

export function useCrewRoomDraft(room: CrewRoom, roster: CrewAgent[], agents: CrewAgent[], onSaved: (room: CrewRoom) => void) {
  const [edits, setEdits] = useState<RoomEdits>({});
  const [saving, setSaving] = useState(false);
  const [lastUpdate, setLastUpdate] = useState<{ repoChanged: boolean }>();
  const [error, setError] = useState('');
  const current = useRef({ room, roster, agents, onSaved });
  const pending = useRef<RoomEdits>({});
  const routingRevision = useRef<number>(undefined);
  const timer = useRef<number>(undefined);
  const inFlight = useRef(false);
  const failed = useRef(false);
  const routingConflict = useRef(false);

  useLayoutEffect(() => { current.current = { room, roster, agents, onSaved }; }, [room, roster, agents, onSaved]);

  const persist = useCallback(async function save() {
    if (inFlight.current || failed.current) return;
    const sent = pending.current;
    const baseline = current.current;
    const { patch, invalidName } = prepareEdits(baseline.room, baseline.roster, sent);
    const hasRouting = hasRoutingChanges(patch);

    // Uma edição posterior continua pendente, mesmo que restaure o valor anterior à requisição.
    function acknowledge() {
      const remaining = { ...pending.current };
      for (const field of Object.keys(sent) as RoomField[]) {
        if (field === 'name' && invalidName) continue;
        if (sent[field] === remaining[field]) delete remaining[field];
      }
      pending.current = remaining;
      setEdits(remaining);
    }

    if (!Object.keys(patch).length) {
      acknowledge();
      if (!hasRoutingChanges(pending.current)) routingRevision.current = undefined;
      return;
    }

    function updateRoom(updated: CrewRoom) {
      const latest = current.current;
      current.current = { ...latest, room: updated, roster: latest.agents.filter((agent) => agent.enabled
        && (updated.settings.bot_ids?.includes(agent.id) ?? agent.spec.chat_instructions === undefined)) };
      latest.onSaved(updated);
      setLastUpdate({ repoChanged: updated.settings.default_repo !== latest.room.settings.default_repo });
    }

    inFlight.current = true;
    setSaving(true);
    try {
      const updated = await crew.saveRoom(baseline.room.id, {
        ...patch,
        ...(hasRouting && { routing_revision: routingRevision.current ?? baseline.room.settings.routing_revision ?? 0 }),
      });
      acknowledge();
      updateRoom(updated);
      if (hasRouting) routingRevision.current = updated.settings.routing_revision ?? 0;
      if (!hasRoutingChanges(pending.current)) routingRevision.current = undefined;
    } catch (reason) {
      failed.current = true;
      const message = channelError(reason) || 'Não foi possível salvar as configurações da sala.';
      routingConflict.current = message.includes('A configuração de bots da sala mudou.');
      if (routingConflict.current) {
        const latest = await crew.rooms().then(({ rooms }) => rooms.find(({ id }) => id === baseline.room.id))
          .catch(() => undefined);
        if (latest) updateRoom(latest);
      }
      setError(routingConflict.current
        ? 'O elenco ou o Coordenador mudou em outro dispositivo. Confira suas escolhas antes de tentar de novo.'
        : message);
    } finally {
      inFlight.current = false;
      setSaving(false);
      if (!failed.current && timer.current === undefined && Object.keys(pending.current).length) void save();
    }
  }, []);

  // Ao trocar de sala, grava as edições que ainda estavam no intervalo de espera.
  useLayoutEffect(() => () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    if (Object.keys(pending.current).length) void persist();
  }, [persist]);

  function edit(changes: RoomEdits) {
    if (hasRoutingChanges(changes)) {
      routingRevision.current ??= current.current.room.settings.routing_revision ?? 0;
    }
    pending.current = { ...pending.current, ...changes };
    setEdits(pending.current);
    if (routingConflict.current) {
      const { room: latestRoom, roster: latestRoster } = current.current;
      if (hasRoutingChanges(prepareEdits(latestRoom, latestRoster, pending.current).patch)) return;
      routingRevision.current = undefined;
      routingConflict.current = false;
    }
    failed.current = false;
    setError('');
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      timer.current = undefined;
      void persist();
    }, AUTOSAVE_DELAY_MS);
  }

  function retry() {
    if (inFlight.current) return;
    if (routingConflict.current) routingRevision.current = current.current.room.settings.routing_revision ?? 0;
    routingConflict.current = false;
    failed.current = false;
    setError('');
    void persist();
  }

  const { patch, invalidName } = prepareEdits(room, roster, edits);
  return {
    values: { ...roomValues(room, roster), ...edits },
    dirty: Object.keys(patch).length > 0, invalidName, saving, lastUpdate, error, edit, retry,
  };
}

export type CrewRoomDraft = ReturnType<typeof useCrewRoomDraft>;
