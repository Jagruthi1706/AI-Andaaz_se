import type { RecipeResponse } from './recipeApi';
import type {
  Ingredient,
  MediaAsset,
  RecipeEvidenceRecord,
  RecipeRecord,
} from '../types/recipe';

function timestamp(seconds: number | null | undefined): string | undefined {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) return undefined;
  const wholeSeconds = Math.floor(seconds);
  const hours = Math.floor(wholeSeconds / 3600);
  const minutes = Math.floor((wholeSeconds % 3600) / 60);
  const remaining = wholeSeconds % 60;
  return [hours, minutes, remaining].map((part) => String(part).padStart(2, '0')).join(':');
}

function mapMediaAssets(response: RecipeResponse, current: RecipeRecord): MediaAsset[] {
  const matched = new Set<string>();
  const backendAssets = response.media_assets.map((asset) => {
    const previous = current.mediaAssets.find((item) =>
      item.registeredAsset?.sample_id === asset.sample_id || item.objectKey === asset.object_key
    );
    if (previous) matched.add(previous.id);
    const type: MediaAsset['type'] = asset.media_type === 'image' ? 'photos' : asset.media_type;
    return {
      id: previous?.id || asset.sample_id,
      type,
      name: asset.original_filename,
      originalFilename: asset.original_filename,
      mimeType: asset.content_type,
      sizeBytes: asset.size_bytes,
      previewUrl: previous?.previewUrl || '',
      uploadStatus: 'uploaded' as const,
      objectKey: asset.object_key,
      registrationStatus: 'registered' as const,
      registeredAsset: asset,
    };
  });
  const preservedLocalAssets = current.mediaAssets.filter((asset) => !matched.has(asset.id));
  const newBackendAssets = backendAssets.filter((asset) => !current.mediaAssets.some((existing) =>
    existing.registeredAsset?.sample_id === asset.registeredAsset?.sample_id || existing.objectKey === asset.objectKey
  ));
  const updatedExistingAssets = current.mediaAssets.map((existing) => backendAssets.find((asset) =>
    asset.registeredAsset?.sample_id === existing.registeredAsset?.sample_id || asset.objectKey === existing.objectKey
  ) || existing);
  return [...updatedExistingAssets, ...newBackendAssets.filter((asset) => !preservedLocalAssets.some((local) => local.objectKey === asset.objectKey))];
}

function mapIngredient(item: NonNullable<RecipeResponse['generated_recipe']>['ingredients'][number]): Ingredient {
  const quantity = item.quantity || '';
  return {
    id: `backend-${item.name}-${item.evidence_ids.join('-')}`,
    name: item.name,
    quantity,
    unit: item.unit || undefined,
    originalExpression: item.original_expression || '',
    confirmationStatus: 'needs_confirmation',
    confidenceNote: `Backend confidence: ${item.confidence}. Verify against the cited source evidence.`,
    confidence: item.confidence,
    evidenceIds: item.evidence_ids,
  };
}

export function mapBackendRecipe(response: RecipeResponse, current: RecipeRecord): RecipeRecord {
  const generated = response.generated_recipe;
  const evidence: RecipeEvidenceRecord[] = response.evidence || [];
  const evidenceById = new Map(evidence.map((item) => [item.evidence_id, item]));
  const generatedTitle = generated?.recipe_name || response.recipe_name || current.title;
  const transcriptEvidence = evidence.filter((item) =>
    item.evidence_type === 'transcript_segment' || item.evidence_type === 'transcript_text'
  );
  const originalConversation = transcriptEvidence.flatMap((item, index) => item.text ? [{
    id: item.evidence_id || `transcript-${index}`,
    quote: item.text,
    translation: '',
    timestamp: timestamp(item.timestamp_seconds),
  }] : []);
  const generatedIngredients = generated?.ingredients.map(mapIngredient) || [];
  const generatedSteps = generated?.steps.map((step) => {
    const linked = step.evidence_ids.map((id) => evidenceById.get(id)).filter((item) => item !== undefined);
    return {
      id: `backend-step-${step.step_number}-${step.evidence_ids.join('-')}`,
      stepNumber: step.step_number,
      title: '',
      instruction: step.instruction,
      originalExpression: step.original_language_text || '',
      originalLanguageText: step.original_language_text || undefined,
      technique: '',
      sensoryCue: '',
      durationHint: '',
      confirmationStatus: 'needs_confirmation' as const,
      timestamp: timestamp(linked.find((item) => item.timestamp_seconds !== null)?.timestamp_seconds),
      ingredientsUsed: step.ingredients_used,
      confidence: step.confidence,
      evidenceIds: step.evidence_ids,
      isEstimated: step.is_estimated,
    };
  }) || [];

  const edited = new Set(current.localEditedFields || []);
  return {
    ...current,
    id: response.recipe_id,
    title: edited.has('title') ? current.title : generatedTitle,
    createdAt: response.created_at || current.createdAt,
    status: current.status === 'processing' ? 'draft' : current.status,
    mediaAssets: mapMediaAssets(response, current),
    ingredients: edited.has('ingredients') ? current.ingredients : generatedIngredients,
    steps: edited.has('steps') ? current.steps : generatedSteps,
    originalConversation: originalConversation.length ? originalConversation : current.originalConversation,
    evidence,
    generatedRecipeLoaded: true,
    generatedRecipePresent: generated !== null,
    generatedRecipeReviewStatus: generated?.review_status,
    generatedRecipeWarnings: generated?.warnings || [],
    missingInformation: generated?.missing_information || [],
    uncertainties: generated?.uncertainties || [],
    detectedLanguages: generated?.languages_detected || [],
    sourceMediaIds: generated?.source_media || [],
    backendRecipeError: undefined,
  };
}
