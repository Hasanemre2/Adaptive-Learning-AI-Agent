// Thin wrapper around the backend REST API (proxied to http://localhost:8010 by Vite).

async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, options)
  if (!response.ok) {
    let detail = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // response had no JSON body
    }
    throw new Error(detail)
  }
  return response.status === 204 ? null : response.json()
}

const json = (method, body) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  health: () => request('/health'),

  listDocuments: () => request('/documents'),
  getDocument: (id) => request(`/documents/${id}`),
  deleteDocument: (id) => request(`/documents/${id}`, { method: 'DELETE' }),
  retryDocument: (id) => request(`/documents/${id}/retry`, { method: 'POST' }),
  getSection: (documentId, sectionId) => request(`/documents/${documentId}/sections/${sectionId}`),
  uploadDocument: (file) => {
    const body = new FormData()
    body.append('file', file)
    return request('/documents', { method: 'POST', body })
  },

  startQuiz: (documentId) => request(`/documents/${documentId}/quizzes`, { method: 'POST' }),
  getQuiz: (id) => request(`/quizzes/${id}`),
  submitQuiz: (id, answers) => request(`/quizzes/${id}/submit`, json('POST', { answers })),
}
