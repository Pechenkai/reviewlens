import type { components, operations } from './schema.generated'

type Schema = components['schemas']

export type Review = Schema['Review']
export type IssueReview = Schema['IssueReview']
export type Dataset = Schema['Dataset']
export type DatasetUploadResponse = Schema['DatasetUploadResponse']
export type AnalysisCreateRequest = Schema['AnalysisCreateRequest']
export type AnalysisCreateResponse = Schema['AnalysisCreateResponse']
export type AnalysisStatus = Schema['AnalysisStatus']
export type AnalysisStage = Schema['AnalysisStage']
export type AnalysisSummary = Schema['AnalysisSummary']
export type AnalysisResult = Schema['AnalysisResponse']
export type Issue = Schema['Issue']
export type IssueDetails = Schema['IssueDetails']
export type IssuePriority = Schema['IssuePriority']
export type ApiError = Schema['ApiError']
export type HealthResponse =
  operations['getHealth']['responses'][200]['content']['application/json']

export interface ReviewLensApi {
  uploadReviews(
    file: File,
    signal?: AbortSignal,
  ): Promise<DatasetUploadResponse>
  loadDemoReviews(signal?: AbortSignal): Promise<DatasetUploadResponse>
  createAnalysis(
    data: AnalysisCreateRequest,
    signal?: AbortSignal,
  ): Promise<AnalysisCreateResponse>
  getAnalysis(analysisId: string, signal?: AbortSignal): Promise<AnalysisResult>
  getIssueDetails(
    analysisId: string,
    issueId: string,
    signal?: AbortSignal,
  ): Promise<IssueDetails>
  getHealth(signal?: AbortSignal): Promise<HealthResponse>
}
