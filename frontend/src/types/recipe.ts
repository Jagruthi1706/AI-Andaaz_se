export type MediaType = 'audio' | 'video' | 'photos';

export type RecordingLanguage = 'Telugu' | 'English' | 'Telugu + English' | 'Other';

export type ProcessingScenario = 'in_progress' | 'completed' | 'partially_completed' | 'failed';
export type RecipeProcessingStatus =
  | 'not_started'
  | 'pending'
  | 'processing'
  | 'completed'
  | 'partially_completed'
  | 'failed';

export type StageStatus = 'waiting' | 'in_progress' | 'completed' | 'failed';

export type ProcessingStageId = 1 | 2 | 3 | 4 | 5;

export type AppView = 'home' | 'my-recipes' | 'preserve' | 'processing' | 'review' | 'detail';

export type RecipeStatus = 'verified' | 'draft' | 'processing';

export type RecipeCategory = 'Sweets' | 'Mains' | 'Beverages' | 'Seasonal' | 'Breakfast' | 'Sides';

export type ConfirmationStatus =
  | 'confirmed'
  | 'needs_confirmation'
  | 'ai_interpretation'
  | 'not_specified';

export interface RegisteredRecipeAsset {
  sample_id: string;
  recipe_id: string;
  media_type: 'audio' | 'video' | 'image';
  original_filename: string;
  content_type: string;
  object_key: string;
  size_bytes: number;
  uploaded_at: string;
  integrity_status: string;
  processing_status: string;
  error_code: string | null;
  error_message: string | null;
  processing_metadata: Record<string, unknown>;
}

export interface MediaAsset {
  id: string;
  type: MediaType;
  name: string;
  /** Upload filename sent to S3 metadata; may differ from the preview label. */
  originalFilename?: string;
  mimeType: string;
  sizeBytes: number;
  /** Temporary browser preview URL (object URL or data URL); never claimed as uploaded to cloud storage. */
  previewUrl: string;
  /** True when captured directly via browser microphone. */
  recorded?: boolean;
  durationSeconds?: number;
  /** Backend upload state; preview URLs and source files remain browser-local. */
  uploadStatus?: 'pending' | 'uploading' | 'uploaded' | 'failed';
  objectKey?: string;
  uploadError?: string;
  registrationStatus?: 'pending' | 'registering' | 'registered' | 'failed';
  registrationError?: string;
  registeredAsset?: RegisteredRecipeAsset;
}

export interface OriginalQuote {
  id: string;
  quote: string;
  translation: string;
  timestamp?: string;
}

export interface Ingredient {
  id: string;
  name: string;
  quantity: string;
  originalExpression: string;
  confirmationStatus: ConfirmationStatus;
  confidenceNote: string;
  unit?: string;
  confidence?: 'low' | 'medium' | 'high';
  evidenceIds?: string[];
}

export interface CookingStep {
  id: string;
  stepNumber: number;
  title: string;
  instruction: string;
  originalExpression: string;
  technique: string;
  sensoryCue: string;
  /** Time only when explicitly stated by the speaker; empty otherwise. */
  durationHint: string;
  confirmationStatus: ConfirmationStatus;
  timestamp?: string;
  originalLanguageText?: string;
  ingredientsUsed?: string[];
  confidence?: 'low' | 'medium' | 'high';
  evidenceIds?: string[];
  isEstimated?: boolean;
}

export interface RecipeEvidenceRecord {
  evidence_id: string;
  evidence_type: string;
  sample_id: string;
  text?: string | null;
  timestamp_seconds?: number | null;
  description?: string | null;
  confidence?: string | null;
  kind?: string | null;
  label?: string | null;
  end_seconds?: number | null;
  language?: string | null;
}

export interface RecipeRecord {
  id: string;
  title: string;
  /** Exact contributor text entered by user (optional; never invented). */
  familyMember: string;
  region: string;
  category: RecipeCategory;
  recordingLanguage: RecordingLanguage;
  otherLanguageDetail?: string;
  imageUrl: string;
  imageAlt: string;
  submittedMedia: MediaType[];
  mediaAssets: MediaAsset[];
  createdAt: string;
  verifiedAt?: string;
  status: RecipeStatus;
  processingJobId?: string;
  processingJobStatus?: RecipeProcessingStatus;
  processingJobStage?: string;
  processingStatusUrl?: string;
  processingWarnings?: string[];
  processingErrorCode?: string;
  processingErrorMessage?: string;
  generatedRecipeLoaded?: boolean;
  generatedRecipePresent?: boolean;
  generatedRecipeReviewStatus?: 'needs_review' | 'provisional';
  generatedRecipeWarnings?: string[];
  missingInformation?: string[];
  uncertainties?: string[];
  detectedLanguages?: string[];
  sourceMediaIds?: string[];
  evidence?: RecipeEvidenceRecord[];
  backendRecipeError?: string;
  localEditedFields?: Array<'title' | 'ingredients' | 'steps'>;
  isSample?: boolean;
  familyStory: string;
  handwrittenNote: string;
  /** Optional times only shown when explicitly provided. */
  prepTime?: string;
  cookTime?: string;
  serves?: string;
  rawNotes?: string;
  originalConversation: OriginalQuote[];
  ingredients: Ingredient[];
  steps: CookingStep[];
  techniques: string[];
  sensoryCues: string[];
}

export interface ProcessingState {
  recipeId: string;
  recipeTitle: string;
  recipeImageUrl: string;
  recipeImageAlt: string;
  submittedMedia: MediaType[];
  scenario: ProcessingScenario;
  activeStage: ProcessingStageId;
  failedStage: ProcessingStageId;
  /** Real status message from API / network layer — never fabricated percentages. */
  statusMessage?: string;
  errorMessage?: string;
  errorCode?: string;
  isLiveRun: boolean;
  jobId?: string;
  backendStatus?: RecipeProcessingStatus;
  backendStage?: string;
  statusUrl?: string;
  warnings?: string[];
  pollingError?: string;
}
