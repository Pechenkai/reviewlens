import { useMutation } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { ApiRequestError } from '../api/errors'
import type {
  AnalysisCreateResponse,
  DatasetUploadResponse,
} from '../api/types'

export type WorkflowPage = 'upload' | 'preview' | 'analysis'
type UploadSource = { type: 'file'; file: File } | { type: 'demo' }

export function useReviewWorkflow() {
  const [page, setPage] = useState<WorkflowPage>('upload')
  const [dataset, setDataset] = useState<DatasetUploadResponse | null>(null)
  const [analysis, setAnalysis] = useState<AnalysisCreateResponse | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [retryAt, setRetryAt] = useState<number | null>(null)
  const submitting = useRef(false)

  const start = useMutation({
    mutationFn: (datasetId: string) =>
      api.createAnalysis({ dataset_id: datasetId }),
    onSuccess: (accepted) => {
      setAnalysis(accepted)
      setPage('analysis')
    },
    onError: (error) => {
      if (error instanceof ApiRequestError && error.status === 429) {
        setRetryAt(Date.now() + (error.retryAfterSeconds ?? 2) * 1000)
      }
    },
    onSettled: () => {
      submitting.current = false
    },
  })

  const upload = useMutation({
    mutationFn: (source: UploadSource) =>
      source.type === 'demo'
        ? api.loadDemoReviews()
        : api.uploadReviews(source.file),
    onSuccess: (accepted) => {
      setDataset(accepted)
      setAnalysis(null)
      start.reset()
      setPage('preview')
    },
    onSettled: () => {
      submitting.current = false
    },
  })

  useEffect(() => {
    if (retryAt === null) return
    const timeout = setTimeout(
      () => setRetryAt(null),
      Math.max(0, retryAt - Date.now()),
    )
    return () => clearTimeout(timeout)
  }, [retryAt])

  function navigate(next: WorkflowPage) {
    if (submitting.current) return
    setPage(next)
  }

  function uploadFrom(source: UploadSource) {
    if (submitting.current) return
    submitting.current = true
    setFileError(null)
    setPage('upload')
    upload.mutate(source)
  }

  function chooseFiles(files: FileList | File[]) {
    if (submitting.current) return
    const file = files[0]
    let message: string | null = null

    if (!file) message = 'Выберите CSV-файл с отзывами.'
    else if (files.length > 1) message = 'Добавьте один CSV-файл за раз.'
    else if (!file.name.toLowerCase().endsWith('.csv'))
      message = 'Выберите файл с расширением .csv.'
    else if (file.size > 5_000_000) message = 'Размер файла превышает 5 МБ.'

    if (message) {
      upload.reset()
      setFileError(message)
      setPage('upload')
    } else {
      uploadFrom({ type: 'file', file })
    }
  }

  function retryUpload() {
    if (upload.variables) uploadFrom(upload.variables)
  }

  function startAnalysis() {
    if (
      !dataset ||
      submitting.current ||
      (retryAt !== null && Date.now() < retryAt)
    )
      return
    submitting.current = true
    start.mutate(dataset.dataset_id)
  }

  function reset() {
    if (submitting.current) return
    setDataset(null)
    setAnalysis(null)
    setFileError(null)
    upload.reset()
    start.reset()
    setPage('upload')
  }

  return {
    page,
    dataset,
    analysis,
    navigate,
    reset,
    chooseFiles,
    loadDemo: () => uploadFrom({ type: 'demo' }),
    retryUpload,
    uploadError: fileError ?? upload.error,
    uploadSource: upload.isPending ? (upload.variables?.type ?? null) : null,
    startAnalysis,
    startError: start.error,
    isStarting: start.isPending,
    isCoolingDown: retryAt !== null,
  }
}
