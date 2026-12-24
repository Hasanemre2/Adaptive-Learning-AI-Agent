import { Link, NavLink, Route, Routes } from 'react-router-dom'
import { api } from './api'
import DocumentPage from './pages/DocumentPage'
import DocumentsPage from './pages/DocumentsPage'
import QuizPage from './pages/QuizPage'
import { useApi } from './useApi'

export default function App() {
  return (
    <>
      <header className="topbar no-print">
        <div className="topbar-inner">
          <Link to="/" className="brand">Adaptive Learning Agent</Link>
          <nav className="topnav">
            <NavLink to="/" end>Documents</NavLink>
          </nav>
          <ProviderStatus />
        </div>
      </header>
      <main className="container">
        <Routes>
          <Route path="/" element={<DocumentsPage />} />
          <Route path="/documents/:id" element={<DocumentPage />} />
          <Route path="/quizzes/:id" element={<QuizPage />} />
          <Route path="*" element={<p>Page not found. <Link to="/">Back to documents</Link></p>} />
        </Routes>
      </main>
    </>
  )
}

// Which language model the backend uses (or that the backend is unreachable).
function ProviderStatus() {
  const { data, error } = useApi(() => api.health(), [])
  if (error) return <span className="provider offline"><span className="dot" />Backend offline</span>
  if (!data) return null
  const name = data.llm_provider === 'mock' ? 'Offline mock model' : data.llm_model
  const title = data.llm_provider === 'mock'
    ? 'Set LLM_PROVIDER in backend/.env'
    : data.llm_fallback_model ? `Fallback: ${data.llm_fallback_model}` : undefined
  return <span className={`provider ${data.llm_provider === 'mock' ? 'mock' : ''}`} title={title}><span className="dot" />{name}</span>
}
