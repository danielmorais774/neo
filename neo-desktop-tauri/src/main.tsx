import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import WorkingMemoryViewer from './components/WorkingMemoryViewer'
import JobsViewer from './components/JobsViewer'
import { WindowService } from './lib'
import { registerViewerShortcuts } from './lib/viewerShortcuts'
import { ThemeProvider } from './themes/ThemeProvider'
import './index.css'
import './styles/themes.css'
import './electronAPI-init'
import { iniciarPausaVisual } from './lib/pausaVisual'

iniciarPausaVisual()

const mode = new URLSearchParams(window.location.search).get('mode')

/** Janela própria do caderno de trabalho (`open_working_memory_window` no Rust).
 *
 * O desvio é AQUI, e não dentro do App como o do `quick-help`: quando o App
 * monta, ele já ligou dois efeitos que não fazem sentido nesta janela — o
 * polling de status do core a cada 8s e o `setNotificationContext('chat')`, que
 * mentiria para o roteador de notificações dizendo que a aba ativa é o chat.
 * A regra de hooks impede sair antes deles lá dentro; aqui o App nem nasce.
 */
const isNotebookWindow = mode === 'working-memory'
/** Janela própria das tarefas em background (`open_jobs_window`), mesmo desvio. */
const isJobsWindow = mode === 'jobs'
const themeSurface = isNotebookWindow || isJobsWindow ? 'viewer' : mode === 'quick-help' ? 'overlay' : 'main'

// ⌘⇧M abre o caderno e ⌘⇧J as tarefas. Registrado AQUI e não em cada janela:
// as três (chat, caderno, tarefas) carregam este mesmo `index.html`, então um
// registro só vale para todas e dá para pular de uma para a outra pelo teclado.
registerViewerShortcuts()

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ThemeProvider surface={themeSurface}>
      {isNotebookWindow ? (
        <WorkingMemoryViewer standalone onClose={() => WindowService.close()} />
      ) : isJobsWindow ? (
        <JobsViewer onClose={() => WindowService.close()} />
      ) : (
        <App />
      )}
    </ThemeProvider>
  </React.StrictMode>,
)
