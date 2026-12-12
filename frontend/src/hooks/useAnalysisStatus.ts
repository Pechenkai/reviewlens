import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { AnalysisResult } from '../api/types'

function isTerminal(result: AnalysisResult | undefined) {
  return result?.status === 'completed' || result?.status === 'failed'
}

export function useAnalysisStatus(datasetId: string, analysisId: string) {
  return useQuery({
    queryKey: ['analysis', datasetId, analysisId],
    queryFn: ({ signal }) => api.getAnalysis(analysisId, signal),
    staleTime: ({ state }) => (isTerminal(state.data) ? Infinity : 0),
    refetchInterval: ({ state }) =>
      state.fetchStatus === 'idle' && !state.error && !isTerminal(state.data)
        ? 2_000
        : false,
    retryOnMount: false,
    refetchOnMount: ({ state }) => {
      if (state.error) return false
      return state.data?.status === 'completed' ? 'always' : true
    },
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })
}
