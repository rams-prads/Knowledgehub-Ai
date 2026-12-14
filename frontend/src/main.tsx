import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// Bundled locally (like KaTeX) so the type renders the same offline.
// Google Sans Flex carries the interface and the answers; Source Serif 4
// is kept for the greeting and for quoted provisions, where the words are
// the university's own.
import '@fontsource-variable/google-sans-flex/wght.css'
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
