import { useCallback, useEffect, useState } from 'react'

// Run `callback` every `ms` milliseconds while `active` is true.
export function usePolling(active, callback, ms = 2000) {
  useEffect(() => {
    if (!active) return undefined
    const timer = setInterval(callback, ms)
    return () => clearInterval(timer)
  }, [active, callback, ms])
}

// Load data from the API and keep loading / error state. `deps` re-run the load.
export function useApi(load, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true })

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, deps)

  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: null }))
    return run()
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => setState({ data: null, error, loading: false }))
  }, [run])

  useEffect(() => {
    reload()
  }, [reload])

  const setData = useCallback((data) => setState({ data, error: null, loading: false }), [])
  return { ...state, reload, setData }
}
