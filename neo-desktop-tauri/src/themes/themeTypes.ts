export const APP_THEMES = ['mint', 'classic', 'zen', 'glassmorphism', 'glassdark', 'minimal', 'claymorphism'] as const;
export type AppTheme = (typeof APP_THEMES)[number];
export const DEFAULT_APP_THEME: AppTheme = 'mint';

export const THEME_LABELS: Record<AppTheme, { title: string; description: string }> = {
  mint: {
    title: 'Menta',
    description: 'Grafite escuro com detalhes em verde suave. Tema padrão do Neo Desktop.',
  },
  classic: {
    title: 'Clássico',
    description: 'Fundo escuro com acentos azuis.',
  },
  zen: {
    title: 'Zen',
    description: 'Verde bioluminescente e ciano, inspirados no tema Zen da ilha da notch.',
  },
  glassmorphism: {
    title: 'Glassmorphism',
    description: 'Transparencia, superficies em vidro e efeitos nativos quando disponiveis.',
  },
  glassdark: {
    title: 'Cyberpunk',
    description: 'HUD cyberpunk 2077: vidro quase-preto, grid e scanline, cantos retos e vermelho neon. Base do Claude Design.',
  },
  minimal: {
    title: 'Minimalista',
    description: 'Visual sutil e neutro em tons de cinza, no estilo do app do ChatGPT no macOS.',
  },
  claymorphism: {
    title: 'Claymorphism',
    description: 'Superficies fofas tipo massinha, cantos arredondados e acento coral. Mais alegre.',
  },
};

/**
 * Tema da ilha da notch (o processo nativo NeoNotchHost, não o webview).
 * Gravado em disco pelo Rust (services/island_theme.rs). Zen e Minimal seguem
 * o "modelo A" do protótipo: a música do navegador fica numa barra acoplada na
 * base da ilha expandida.
 */
export type NotchTheme = 'cyberpunk' | 'zen' | 'minimal';

export const NOTCH_THEMES: NotchTheme[] = ['cyberpunk', 'zen', 'minimal'];

export const NOTCH_THEME_LABELS: Record<NotchTheme, { title: string; description: string }> = {
  cyberpunk: {
    title: 'Cyberpunk',
    description: 'HUD vermelho neon, cantos retos e mola elástica. A ilha de sempre.',
  },
  zen: {
    title: 'Zen',
    description: 'Verde bioluminescente, ondas líquidas e entrada em cascata. Música acoplada na base.',
  },
  minimal: {
    title: 'Minimal',
    description: 'Preto fosco monocromático, abertura líquida sem quique. Música acoplada na base.',
  },
};
