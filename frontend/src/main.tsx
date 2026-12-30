import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { wakeServer } from './api'
import App from './App.tsx'

void wakeServer()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
