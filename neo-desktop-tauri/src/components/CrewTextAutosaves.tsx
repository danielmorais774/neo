import { useEffect, useEffectEvent } from 'react';
import { crewFiles, updateTextDocument, type OpenTextDocument, type UpdateRoomTextDocuments, type UpdateTextDocuments } from '../lib/crewFiles';

const AUTOSAVE_DELAY_MS = 700;

function CrewTextAutosave({ file, updateFiles }: { file: OpenTextDocument; updateFiles: UpdateTextDocuments }) {
  const { id, draft, text, revision, editedAt, saving, saveError } = file;
  const save = useEffectEvent(async (expectedDraft: string, expectedRevision: string, expectedEdit?: number) => {
    if (saving || saveError || draft === text ||
        draft !== expectedDraft || revision !== expectedRevision || editedAt !== expectedEdit) return;
    updateFiles(updateTextDocument(id, { saving: true }));
    try {
      const nextRevision = await crewFiles.save(id, revision, draft);
      updateFiles(updateTextDocument(id, { revision: nextRevision, text: draft, saved: true, saving: false }));
    } catch (error) {
      updateFiles(updateTextDocument(id, { saveError: String(error), saving: false }));
    }
  });

  useEffect(() => {
    if (saving || saveError || text === draft) return;
    const delay = Math.max(0, (editedAt ?? 0) + AUTOSAVE_DELAY_MS - Date.now());
    const timer = window.setTimeout(() => void save(draft, revision, editedAt), delay);
    return () => window.clearTimeout(timer);
  }, [draft, text, revision, editedAt, saving, saveError]);

  return null;
}

export default function CrewTextAutosaves({ rooms, updateRoom }: {
  rooms: Record<string, OpenTextDocument[]>;
  updateRoom: UpdateRoomTextDocuments;
}) {
  return Object.entries(rooms).flatMap(([room, files]) => files.map((file) =>
    <CrewTextAutosave key={`${room}/${file.id}`} file={file} updateFiles={(update) => updateRoom(room, update)} />));
}
