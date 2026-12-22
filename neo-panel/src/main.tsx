import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import {
  CORE_BASE,
  IS_DEV_PANEL,
  clearSession,
  currentToken,
  ensureFreshToken,
  refreshSession,
} from './lib/auth'

if (IS_DEV_PANEL) document.title = 'Neo Panel Dev'

const CORE_ORIGIN = new URL(CORE_BASE).origin

// Só o neo-core recebe o JWT — e só um 401 dele pode encerrar a sessão.
// Casar por pathname (`/api/`) fazia um 401 do neo-vision (:5011) ou do ESP32
// deslogar o painel, embora o core estivesse perfeito. Em dev, o `/api/`
// relativo passa pelo proxy do vite e continua sendo alvo.
function isNeoCoreTarget(requestUrl: URL): boolean {
  if (!requestUrl.pathname.startsWith('/api/')) return false
  return requestUrl.origin === CORE_ORIGIN || requestUrl.origin === window.location.origin
}

// Toda chamada ao neo-core leva a credencial do usuário logado.
//
// O que estava aqui era uma CONSTANTE: um JWT estático, commitado, sem prazo e
// sem dono (`sub: "neo-panel"`). Agora o token vem do login
// (`lib/auth.ts`), é renovado antes de vencer, e um 401 seguido de refresh
// sem sucesso encerra a sessão em vez de virar tela quebrada sem explicação.
// Ver neo-core/docs/api-auth-plan.md.
const originalFetch = window.fetch.bind(window)
window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
  const request = new Request(input, init)
  const requestUrl = new URL(request.url)
  if (!isNeoCoreTarget(requestUrl)) return originalFetch(request)

  // As rotas de login não levam (e não podem levar) credencial.
  if (requestUrl.pathname.startsWith('/api/v1/auth/')) return originalFetch(request)

  await ensureFreshToken()

  // Clonar a requisição preserva o corpo (JSON/FormData) para a repetição.
  const comToken = (): Request => {
    const headers = new Headers(request.headers)
    const token = currentToken()
    if (token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`)
    }
    return new Request(request.clone(), { headers })
  }

  const response = await originalFetch(comToken())
  if (response.status === 401) {
    // 401 pode ser só o access token vencido no servidor (skew de relógio,
    // requisição longa). Renova de verdade e repete UMA vez antes de deslogar.
    const resultado = await refreshSession()
    if (resultado === 'ok') {
      const repetida = await originalFetch(comToken())
      if (repetida.status !== 401) return repetida
    }
    // 'transient' = core instável: mantém a sessão para ela se recuperar
    // quando ele voltar. 'dead' = refresh inválido: aí sim encerra.
    if (resultado !== 'transient') clearSession()
  }
  return response
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
