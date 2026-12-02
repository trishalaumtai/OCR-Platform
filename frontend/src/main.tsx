import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
// Sets up the interface language before the first render.
import './i18n/i18n'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
