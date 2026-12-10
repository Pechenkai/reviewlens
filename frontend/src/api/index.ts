import { createMockApi, readMockScenario } from '../mocks/api'
import { createHttpApi } from './client'
import { useMockApi } from './config'
import type { ReviewLensApi } from './types'

export const api: ReviewLensApi = useMockApi
  ? createMockApi(readMockScenario(import.meta.env.VITE_MOCK_SCENARIO))
  : createHttpApi({
      baseUrl: import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000',
    })
