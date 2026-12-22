type Distance = 'perto' | 'normal' | 'longe' | 'lado';
type Category = 'chamada' | 'confusor' | 'controle' | 'mencao';

export interface WakePrompt {
  text: string;
  category: Category;
  distance: Distance;
  style: string;
}

export const distances: Record<Distance, string> = {
  perto: '20 cm',
  normal: '60 cm',
  longe: '2–3 m',
  lado: 'De lado',
};

export const categories: Record<Category, string> = {
  chamada: 'Chamadas de ativação',
  confusor: 'Confusores',
  controle: 'Fala comum',
  mencao: 'Menções a Axios',
};

export const scriptVersion = 'axios-1';
const distancesInOrder: Distance[] = ['normal', 'perto', 'longe', 'lado'];
const commands = [
  'que horas são?',
  'como está o tempo?',
  'qual é a data de hoje?',
  'me conta uma curiosidade.',
  'o que você consegue fazer?',
];
const confusable = [
  ['Acesso', 'O acesso caiu.'],
  ['Ações', 'Essas ações subiram.'],
  ['Eixos', 'Olha os eixos do gráfico.'],
  ['Óxidos', 'Esses óxidos estão na amostra.'],
  ['Axioma', 'Esse axioma serve de ponto de partida.'],
  ['Aí, ó', 'Aí, ó, ficou pronto.'],
];

export const wakeScript: WakePrompt[] = [
  ...Array.from({ length: 10 }, (_, index): WakePrompt => ({
    text: 'Axios',
    category: 'chamada',
    distance: distancesInOrder[index % distancesInOrder.length],
    style: ['Tom normal', 'Fale mais baixo', 'Fale mais rápido'][index % 3],
  })),
  ...['Faça uma pausa antes do comando', 'Emende o comando'].flatMap((style) =>
    commands.map((command, index): WakePrompt => ({
      text: `Axios, ${command}`,
      category: 'chamada',
      distance: distancesInOrder[index % distancesInOrder.length],
      style,
    })),
  ),
  ...confusable.flatMap((examples) =>
    examples.map((text): WakePrompt => ({
      text, category: 'confusor', distance: 'normal', style: 'Fala natural',
    })),
  ),
  ...['Ei', 'Neo', 'Ei Neo', 'Pare', 'Que horas são?', 'Liga a luz da sala'].map(
    (text): WakePrompt => ({ text, category: 'controle', distance: 'normal', style: 'Fala natural' }),
  ),
  ...['normal', 'longe'].flatMap((distance) =>
    ['Eu instalei o Axios ontem.', 'O Axios devolveu um erro.', 'Compara Axios e Fetch.'].map(
      (text): WakePrompt => ({
        text, category: 'mencao', distance: distance as Distance, style: 'Conversa, como se estivesse falando com alguém',
      }),
    ),
  ),
];

export const speakerScript: WakePrompt[] = [
  ...Array.from({ length: 6 }, (_, index): WakePrompt => ({
    text: 'Axios', category: 'chamada', distance: distancesInOrder[index % 4],
    style: 'Só a palavra, na sua pronúncia habitual',
  })),
  ...['perto', 'normal', 'longe'].flatMap((distance) =>
    [
      'Axios, que horas são agora?',
      'Axios, me conta como está o tempo hoje.',
      'Hoje eu estou gravando minha voz para usar o Neo.',
      'Quero conversar com o assistente de maneira natural.',
    ].map((text): WakePrompt => ({
      text, category: 'chamada', distance: distance as Distance, style: 'Sua voz habitual, sem imitar outra pessoa',
    })),
  ),
];
