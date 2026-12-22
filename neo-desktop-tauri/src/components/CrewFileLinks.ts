import { createContext } from 'react';
import type { OpenTextLink } from '../lib/crewFiles';

export const CrewFileLinks = createContext<OpenTextLink | undefined>(undefined);
