import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
// index.css asks for Inter; bundle it locally (like KaTeX) so it resolves
// offline instead of silently falling back to Segoe UI.
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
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
