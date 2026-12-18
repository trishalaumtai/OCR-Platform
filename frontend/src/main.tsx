import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { i18nReady } from './i18n/i18n'
import './index.css'
import { watchForNewVersion } from './utils/newVersion'

// Before anything is lazily loaded: a tab left open across a deployment shows a reload banner.
watchForNewVersion()

// Wait for the saved interface language before the first render (no English flash).
await i18nReady

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
