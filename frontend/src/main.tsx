import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Bundled locally (like KaTeX) so the type renders the same offline.
// IBM Plex Sans carries the interface; Source Serif 4 carries the rule
// text and the answers built from it.
import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'
import '@fontsource/source-serif-4/400.css'
import '@fontsource/source-serif-4/400-italic.css'
import '@fontsource/source-serif-4/600.css'
import './index.css'
import App from './App.tsx'
import AuthGate from './components/auth/AuthGate'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthGate>
      <App />
    </AuthGate>
  </StrictMode>,
)
