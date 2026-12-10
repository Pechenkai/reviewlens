export const useMockApi =
  import.meta.env.VITE_USE_MOCK_API === undefined
    ? import.meta.env.DEV
    : import.meta.env.VITE_USE_MOCK_API === 'true'
