import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { AnalysisPanel } from './components/AnalysisPanel'
import { PreviewPanel } from './components/PreviewPanel'
import { UploadPanel } from './components/UploadPanel'
import { WorkflowLayout } from './components/WorkflowLayout'
import { useReviewWorkflow } from './hooks/useReviewWorkflow'

function ReviewWorkspace() {
  const workflow = useReviewWorkflow()
  const fileInput = useRef<HTMLInputElement>(null)
  const { page, dataset, analysis } = workflow
  const browse = () => fileInput.current?.click()
  const start = {
    startError: workflow.startError,
    isStarting: workflow.isStarting,
    isCoolingDown: workflow.isCoolingDown,
    onStart: workflow.startAnalysis,
    onReset: workflow.reset,
  }

  return (
    <WorkflowLayout
      page={page}
      busy={workflow.uploadSource !== null || workflow.isStarting}
      hasDataset={dataset !== null}
      hasAnalysis={analysis !== null}
      onReset={workflow.reset}
      onNavigate={workflow.navigate}
    >
      <input
        ref={fileInput}
        hidden
        type="file"
        accept=".csv"
        aria-label="CSV-файл"
        onChange={(event) => {
          if (event.currentTarget.files)
            workflow.chooseFiles(event.currentTarget.files)
          event.currentTarget.value = ''
        }}
      />

      {page === 'upload' && (
        <UploadPanel
          pending={workflow.uploadSource}
          error={workflow.uploadError}
          onBrowse={browse}
          onFiles={workflow.chooseFiles}
          onDemo={workflow.loadDemo}
          onRetry={workflow.retryUpload}
        />
      )}
      {page === 'preview' && dataset && (
        <PreviewPanel
          dataset={dataset}
          hasAnalysis={analysis !== null}
          onReplace={browse}
          onShowAnalysis={() => workflow.navigate('analysis')}
          {...start}
        />
      )}
      {page === 'analysis' && dataset && analysis && (
        <AnalysisPanel dataset={dataset} analysis={analysis} {...start} />
      )}
    </WorkflowLayout>
  )
}

export default function App() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { networkMode: 'always', retry: false },
          mutations: { networkMode: 'always', retry: false },
        },
      }),
  )

  return (
    <QueryClientProvider client={queryClient}>
      <ReviewWorkspace />
    </QueryClientProvider>
  )
}
