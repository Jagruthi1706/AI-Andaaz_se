import type {
  MediaType,
  RecordingLanguage,
  RecipeCategory,
  RecipeProcessingStatus,
  RegisteredRecipeAsset,
} from '../types/recipe';

/** The legacy Express endpoint remains available until the UI switches over. */
const LEGACY_API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const API_BASE_URL = `${LEGACY_API_BASE_URL}/api/v1`;

export const PROCESS_RECIPE_ENDPOINT = `${LEGACY_API_BASE_URL}/api/process-recipe`;
export const FASTAPI_BASE_URL = API_BASE_URL;

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly detail?: unknown;

  constructor(message: string, status: number, code?: string, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export interface HealthResponse {
  status: string;
}

export type BackendMediaType = 'audio' | 'video' | 'image';
export type { RecipeProcessingStatus } from '../types/recipe';

export interface RecipeCreateRequest {
  recipe_name?: string | null;
}

export interface RecipeAssetRegisterRequest {
  object_key: string;
  original_filename: string;
}

export type RecipeAsset = RegisteredRecipeAsset;

export interface RecipeEvidence {
  evidence_id: string;
  evidence_type: string;
  sample_id: string;
  text: string | null;
  timestamp_seconds: number | null;
  description: string | null;
  confidence: string | null;
  kind: string | null;
  label: string | null;
  end_seconds: number | null;
  language: string | null;
}

export interface RecipeIngredient {
  name: string;
  quantity: string | null;
  unit: string | null;
  original_expression: string | null;
  confidence: 'low' | 'medium' | 'high';
  evidence_ids: string[];
}

export interface RecipeStep {
  step_number: number;
  instruction: string;
  original_language_text: string | null;
  ingredients_used: string[];
  evidence_ids: string[];
  confidence: 'low' | 'medium' | 'high';
  is_estimated: boolean;
}

export interface GeneratedRecipe {
  recipe_id: string;
  recipe_name: string | null;
  languages_detected: string[];
  ingredients: RecipeIngredient[];
  steps: RecipeStep[];
  missing_information: string[];
  uncertainties: string[];
  warnings: string[];
  source_media: string[];
  review_status: 'needs_review' | 'provisional';
}

export interface RecipeResponse {
  recipe_id: string;
  recipe_name: string | null;
  created_at: string;
  updated_at: string;
  processing_status: RecipeProcessingStatus;
  media_assets: RecipeAsset[];
  generated_recipe: GeneratedRecipe | null;
  evidence: RecipeEvidence[];
  archived: boolean;
}

export interface RecipeListResponse {
  items: RecipeResponse[];
}

export interface PresignUploadRequest {
  filename: string;
  content_type: string;
  size_bytes: number;
}

export interface PresignedUploadResponse {
  upload_url: string;
  object_key: string;
  method: string;
  expires_in: number;
  required_headers: Record<string, string>;
}

export interface RecipeProcessingAccepted {
  job_id: string;
  recipe_id: string;
  status: RecipeProcessingStatus;
  status_url: string;
}

/** stage is intentionally an open string; the backend does not define a fixed stage enum. */
export interface RecipeProcessingJob {
  job_id: string;
  recipe_id: string;
  status: RecipeProcessingStatus;
  stage: string;
  created_at: string;
  updated_at: string;
  error_code: string | null;
  error_message: string | null;
  result: Record<string, unknown> | null;
}

interface ApiErrorBody {
  detail?: unknown;
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch {
    throw new ApiError(`Could not reach the Andaaz Se API (${path}).`, 0, 'network_error');
  }

  const contentType = response.headers.get('content-type') || '';
  const body: unknown = contentType.includes('application/json')
    ? await response.json().catch(() => undefined)
    : undefined;

  if (!response.ok) {
    throw toApiError(response.status, body as ApiErrorBody | undefined);
  }
  if (response.status === 204) return undefined as T;
  return body as T;
}

function toApiError(status: number, body?: ApiErrorBody): ApiError {
  const detail = body?.detail;
  if (typeof detail === 'object' && detail !== null) {
    const error = detail as { code?: unknown; message?: unknown };
    if (typeof error.message === 'string') {
      return new ApiError(
        error.message,
        status,
        typeof error.code === 'string' ? error.code : undefined,
        detail
      );
    }
  }
  if (typeof detail === 'string') return new ApiError(detail, status, undefined, detail);
  return new ApiError(`Andaaz Se API request failed (HTTP ${status}).`, status, undefined, detail);
}

function jsonRequest(method: string, value?: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    ...(value === undefined ? {} : { body: JSON.stringify(value) }),
  };
}

function recipePath(recipeId: string): string {
  return `/recipes/${encodeURIComponent(recipeId)}`;
}

export function getHealth(): Promise<HealthResponse> {
  return requestJson('/health');
}

export function createRecipe(payload: RecipeCreateRequest = {}): Promise<RecipeResponse> {
  return requestJson('/recipes', jsonRequest('POST', payload));
}

export function getRecipe(recipeId: string, signal?: AbortSignal): Promise<RecipeResponse> {
  return requestJson(recipePath(recipeId), { signal });
}

export function listRecipes(options: { limit?: number } = {}): Promise<RecipeListResponse> {
  const query = options.limit === undefined ? '' : `?limit=${encodeURIComponent(String(options.limit))}`;
  return requestJson(`/recipes${query}`);
}

export function presignUpload(payload: PresignUploadRequest): Promise<PresignedUploadResponse> {
  return requestJson('/uploads/presign', jsonRequest('POST', payload));
}

/** PUT raw bytes to S3. Errors deliberately exclude the signed URL and response body. */
export async function uploadFileToS3(
  file: File | Blob,
  upload: PresignedUploadResponse
): Promise<void> {
  let response: Response;
  try {
    response = await fetch(upload.upload_url, {
      method: upload.method,
      headers: upload.required_headers,
      body: file,
    });
  } catch {
    throw new ApiError('Could not upload the file to storage. Check the network and S3 CORS configuration.', 0, 's3_upload_network_error');
  }
  if (!response.ok) {
    throw new ApiError(`S3 upload failed (HTTP ${response.status}).`, response.status, 's3_upload_failed');
  }
}

export function registerRecipeAsset(
  recipeId: string,
  payload: RecipeAssetRegisterRequest
): Promise<RecipeAsset> {
  return requestJson(`${recipePath(recipeId)}/assets`, jsonRequest('POST', payload));
}

export function getRecipeAssets(recipeId: string): Promise<RecipeAsset[]> {
  return requestJson(`${recipePath(recipeId)}/assets`);
}

export function startRecipeProcessing(recipeId: string): Promise<RecipeProcessingAccepted> {
  return requestJson(`${recipePath(recipeId)}/process`, jsonRequest('POST'));
}

export function getRecipeProcessingJob(
  recipeId: string,
  jobId: string,
  signal?: AbortSignal
): Promise<RecipeProcessingJob> {
  return requestJson(`${recipePath(recipeId)}/processing/${encodeURIComponent(jobId)}`, { signal });
}

/**
 * Legacy Express/Gemini request and response types remain for the current UI.
 * Phase 1 adds the FastAPI client without changing application orchestration.
 */
export interface ProcessRecipeRequest {
  title: string;
  familyMember: string;
  region: string;
  category: RecipeCategory;
  recordingLanguage: RecordingLanguage;
  otherLanguageDetail?: string;
  notes: string;
  mediaTypes: MediaType[];
  files: Array<{ name: string; mimeType: string; dataBase64: string }>;
}

export interface ProcessRecipeResponsePayload {
  title?: string;
  familyStory?: string;
  handwrittenNote?: string;
  region?: string;
  prepTime?: string;
  cookTime?: string;
  serves?: string;
  originalConversation?: Array<{ quote: string; translation: string; timestamp?: string }>;
  ingredients?: Array<{
    name: string;
    quantity: string;
    originalExpression: string;
    uncertain: boolean;
    confidenceNote: string;
  }>;
  steps?: Array<{
    stepNumber: number;
    title: string;
    instruction: string;
    originalExpression?: string;
    technique: string;
    sensoryCue: string;
    durationHint: string;
    timestamp?: string;
  }>;
  techniques?: string[];
  sensoryCues?: string[];
}

export interface ProcessRecipeResult {
  ok: boolean;
  recipe?: ProcessRecipeResponsePayload;
  error?: string;
  status?: number;
}

/** @deprecated The existing application still uses this until Phase 2. */
export async function processRecipeMemory(payload: ProcessRecipeRequest): Promise<ProcessRecipeResult> {
  try {
    const response = await fetch(PROCESS_RECIPE_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const contentType = response.headers.get('content-type') || '';
    const data = contentType.includes('application/json')
      ? ((await response.json()) as { recipe?: ProcessRecipeResponsePayload; error?: string })
      : {};
    if (!response.ok || !data.recipe) {
      return {
        ok: false,
        status: response.status,
        error: data.error || `Recipe processing failed (HTTP ${response.status}).`,
      };
    }
    return { ok: true, recipe: data.recipe, status: response.status };
  } catch {
    return { ok: false, error: 'Could not reach the current recipe processing service.' };
  }
}

export function getConfiguredApiBaseLabel(): string {
  return API_BASE_URL;
}
