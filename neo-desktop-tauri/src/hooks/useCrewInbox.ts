import { useEffect, useState } from 'react';
import { crew, type CrewAction } from '../lib/crew';

export function useCrewInbox(active: boolean) {
  const [items, setItems] = useState<CrewAction[]>([]);
  useEffect(() => {
    if (!active) return;
    let open = true;
    let timer: number;
    async function reload() {
      let wait = 3000;
      try {
        const result = await crew.inbox();
        if (open) setItems(result.items);
        if (!result.enabled) wait = 15000;
      } catch {
        if (open) setItems([]);
        wait = 15000;
      }
      if (open) timer = window.setTimeout(() => void reload(), wait);
    }
    void reload();
    return () => {
      open = false;
      window.clearTimeout(timer);
    };
  }, [active]);
  return active ? items : [];
}
