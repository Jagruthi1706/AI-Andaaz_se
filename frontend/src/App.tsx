import { useCallback, useEffect, useRef, useState } from 'react';
import { Footer } from './components/Footer';
import { Header } from './components/Header';
import { HomeView } from './components/HomeView';
import { MyRecipesView } from './components/MyRecipesView';
import { PreserveRecipeView, type PreserveSubmissionPayload } from './components/PreserveRecipeView';
import { PrivacyModal } from './components/PrivacyModal';
import { ProcessingView } from './components/ProcessingView';
import { GeneratedRecipeNotices } from './components/GeneratedRecipeNotices';
import { RecipeDetailView } from './components/RecipeDetailView';
import { RecipeNotFoundView } from './components/RecipeNotFoundView';
import { RecipeReviewView } from './components/RecipeReviewView';
import { HERITAGE_IMAGES, SEED_RECIPES } from './data/seedRecipes';
import { buildPath, parseRoute } from './lib/router';
import { mapBackendRecipe } from './services/recipeAdapter';
import {
  ApiError,
  createRecipe,
  getRecipe,
  getRecipeAssets,
  getRecipeProcessingJob,
  presignUpload,
  registerRecipeAsset,
  startRecipeProcessing,
  uploadFileToS3,
  type RecipeProcessingAccepted,
  type RecipeProcessingJob,
} from './services/recipeApi';
import type {
  AppView,
  ProcessingScenario,
  ProcessingState,
  RecipeRecord,
  RecipeProcessingStatus,
} from './types/recipe';

const STORAGE_KEY = 'ai_andaaz_se_recipes_v2';

function loadInitialRecipes(): RecipeRecord[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return SEED_RECIPES;
    const parsed = JSON.parse(raw) as RecipeRecord[];
    return Array.isArray(parsed) && parsed.length > 0 ? parsed : SEED_RECIPES;
  } catch {
    return SEED_RECIPES;
  }
}

function serializeRecipesForStorage(recipes: RecipeRecord[]): string {
  // Strip ephemeral blob: URLs so localStorage stays valid and small across reloads
  const sanitized = recipes.map((r) => ({
    ...r,
    mediaAssets: r.mediaAssets.map((a) => ({
      ...a,
      previewUrl: a.previewUrl.startsWith('blob:') ? '' : a.previewUrl,
    })),
  }));
  return JSON.stringify(sanitized);
}

function getCategoryImage(category: RecipeRecord['category']): string {
  switch (category) {
    case 'Sweets':
      return HERITAGE_IMAGES.gajarHalwa;
    case 'Beverages':
      return HERITAGE_IMAGES.masalaChai;
    case 'Seasonal':
      return HERITAGE_IMAGES.amrasPuri;
    default:
      return HERITAGE_IMAGES.dalMakhani;
  }
}

function isActiveProcessingStatus(status?: RecipeProcessingStatus): boolean {
  return status === 'pending' || status === 'processing';
}

function scenarioForStatus(status?: RecipeProcessingStatus): ProcessingScenario {
  if (status === 'completed') return 'completed';
  if (status === 'partially_completed') return 'partially_completed';
  if (status === 'failed') return 'failed';
  return 'in_progress';
}

function warningsForJob(job: RecipeProcessingJob, existing: string[] = []): string[] {
  const value = job.result?.warnings;
  const jobWarnings = Array.isArray(value) ? value.filter((warning): warning is string => typeof warning === 'string') : [];
  return [...new Set([...existing, ...jobWarnings])];
}

function describeBackendStage(stage?: string, status?: RecipeProcessingStatus): string {
  const known: Record<string, string> = {
    queued: 'Your recipe is queued for processing.',
    starting: 'The backend is preparing your media.',
    awaiting_transcription: 'The backend is waiting for audio transcription to finish.',
    completed: 'Backend processing completed.',
    partial: 'Backend processing completed with partial results.',
    failed: 'Backend processing failed.',
    recovered_after_restart: 'Processing resumed after a backend restart.',
  };
  if (stage && known[stage]) return known[stage];
  if (stage) return `Backend stage: ${stage.replaceAll('_', ' ')}.`;
  if (status === 'pending') return 'Your recipe is queued for processing.';
  if (status === 'processing') return 'The backend is processing your recipe.';
  return 'Waiting for the backend to report status.';
}

function processingStateForRecipe(recipe: RecipeRecord): ProcessingState {
  const hasBackendJob = Boolean(recipe.processingJobId);
  const status = recipe.processingJobStatus;
  return {
    recipeId: recipe.id,
    recipeTitle: recipe.title,
    recipeImageUrl: recipe.imageUrl,
    recipeImageAlt: recipe.imageAlt,
    submittedMedia: recipe.submittedMedia,
    scenario: hasBackendJob ? scenarioForStatus(status) : recipe.status === 'verified' ? 'completed' : 'failed',
    activeStage: 2,
    failedStage: 2,
    statusMessage: hasBackendJob ? describeBackendStage(recipe.processingJobStage, status) : undefined,
    errorMessage: recipe.processingErrorMessage || (!hasBackendJob && recipe.status !== 'verified' ? 'No backend processing job is recorded for this recipe.' : undefined),
    errorCode: recipe.processingErrorCode,
    isLiveRun: hasBackendJob && isActiveProcessingStatus(status),
    jobId: recipe.processingJobId,
    backendStatus: status,
    backendStage: recipe.processingJobStage,
    statusUrl: recipe.processingStatusUrl,
    warnings: recipe.processingWarnings || [],
  };
}

function waitForPollDelay(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const finish = () => {
      window.clearTimeout(timer);
      signal.removeEventListener('abort', finish);
      resolve();
    };
    const timer = window.setTimeout(finish, milliseconds);
    signal.addEventListener('abort', finish, { once: true });
  });
}

export default function App() {
  const [recipes, setRecipes] = useState<RecipeRecord[]>(loadInitialRecipes);

  const initialRoute = parseRoute(window.location.pathname);
  const [activeView, setActiveView] = useState<AppView>(initialRoute.view);
  const [selectedRecipeId, setSelectedRecipeId] = useState<string>(initialRoute.recipeId || '');
  const [privacyOpen, setPrivacyOpen] = useState(false);
  const [collectionNotice, setCollectionNotice] = useState('');
  const [pollingEpoch, setPollingEpoch] = useState(0);

  const [processingState, setProcessingState] = useState<ProcessingState>(() => {
    const initialList = loadInitialRecipes();
    const matched = initialRoute.recipeId
      ? initialList.find((r) => r.id === initialRoute.recipeId)
      : initialList[0];
    const target = matched ?? initialList[0] ?? SEED_RECIPES[0];
    return processingStateForRecipe(target);
  });

  const selectedMediaByRecipeRef = useRef(new Map<string, PreserveSubmissionPayload['mediaFiles']>());
  const uploadedObjectKeysRef = useRef(new Map<string, string>());
  const registeredAssetsRef = useRef(new Map<string, RecipeRecord['mediaAssets'][number]['registeredAsset']>());

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, serializeRecipesForStorage(recipes));
    } catch {
      // Ignore storage quota errors gracefully
    }
  }, [recipes]);

  // Poll only while the processing screen is open. Each request is sequential and
  // the abort controller prevents a stale response after navigation/unmount.
  const pollingRecipe = recipes.find((recipe) => recipe.id === selectedRecipeId);
  useEffect(() => {
    const recipe = pollingRecipe;
    const jobId = recipe?.processingJobId;
    if (activeView !== 'processing' || !recipe || !jobId || !isActiveProcessingStatus(recipe.processingJobStatus)) return;

    const controller = new AbortController();
    let cancelled = false;
    const poll = async () => {
      let consecutiveFailures = 0;
      while (!cancelled && !controller.signal.aborted) {
        try {
          const job = await getRecipeProcessingJob(recipe.id, jobId, controller.signal);
          if (cancelled || controller.signal.aborted) return;
          consecutiveFailures = 0;
          const warnings = warningsForJob(job, recipe.processingWarnings || []);
          const statusMessage = describeBackendStage(job.stage, job.status);
          setRecipes((current) => current.map((item) => item.id !== recipe.id ? item : {
            ...item,
            status: isActiveProcessingStatus(job.status) ? 'processing' : item.status === 'processing' ? 'draft' : item.status,
            processingJobStatus: job.status,
            processingJobStage: job.stage,
            processingWarnings: warnings,
            processingErrorCode: job.error_code || undefined,
            processingErrorMessage: job.error_message || undefined,
          }));
          setProcessingState((current) => current.recipeId !== recipe.id || current.jobId !== jobId ? current : {
            ...current,
            scenario: scenarioForStatus(job.status),
            backendStatus: job.status,
            backendStage: job.stage,
            statusMessage,
            errorMessage: job.error_message || undefined,
            errorCode: job.error_code || undefined,
            warnings,
            pollingError: undefined,
            isLiveRun: isActiveProcessingStatus(job.status),
          });
          if (!isActiveProcessingStatus(job.status)) {
            return;
          }
          await waitForPollDelay(2000, controller.signal);
        } catch (error) {
          if (cancelled || controller.signal.aborted) return;
          const retryable = !(error instanceof ApiError)
            || error.status === 0
            || error.status === 429
            || error.status >= 500;
          if (!retryable) {
            setProcessingState((current) => current.recipeId === recipe.id && current.jobId === jobId
              ? { ...current, pollingError: error instanceof ApiError ? error.message : 'Could not retrieve processing status.' }
              : current);
            return;
          }
          consecutiveFailures += 1;
          if (consecutiveFailures > 5) {
            setProcessingState((current) => current.recipeId === recipe.id && current.jobId === jobId
              ? { ...current, pollingError: 'Status checks paused after repeated connection errors. You can resume them from this screen.' }
              : current);
            return;
          }
          await waitForPollDelay(Math.min(2000 * 2 ** (consecutiveFailures - 1), 10000), controller.signal);
        }
      }
    };
    void poll();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [activeView, pollingEpoch, pollingRecipe?.id, pollingRecipe?.processingJobId, pollingRecipe?.processingJobStatus]);

  // Local storage may contain a terminal job before generated data was fetched
  // (for example, after a refresh). Refresh when opening review or detail.
  const displayedRecipe = recipes.find((recipe) => recipe.id === selectedRecipeId);
  useEffect(() => {
    if (!displayedRecipe || displayedRecipe.generatedRecipeLoaded
      || !['completed', 'partially_completed', 'failed'].includes(displayedRecipe.processingJobStatus || '')) return;
    const controller = new AbortController();
    let cancelled = false;
    void getRecipe(displayedRecipe.id, controller.signal).then((response) => {
      if (!cancelled) setRecipes((current) => current.map((item) => item.id === displayedRecipe.id ? mapBackendRecipe(response, item) : item));
    }).catch((error: unknown) => {
      if (!cancelled) {
        const message = error instanceof ApiError ? error.message : 'Unable to retrieve the generated recipe.';
        setRecipes((current) => current.map((item) => item.id === displayedRecipe.id ? { ...item, backendRecipeError: message } : item));
      }
    });
    return () => { cancelled = true; controller.abort(); };
  }, [activeView, displayedRecipe?.id, displayedRecipe?.generatedRecipeLoaded, displayedRecipe?.processingJobStatus]);

  // Sync browser Back/Forward navigation
  useEffect(() => {
    const onPopState = () => {
      const matched = parseRoute(window.location.pathname);
      setActiveView(matched.view);
      setSelectedRecipeId(matched.recipeId || '');
      if (matched.view === 'processing' && matched.recipeId) {
        const target = recipes.find((r) => r.id === matched.recipeId);
        if (target) setProcessingState(processingStateForRecipe(target));
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, [recipes]);

  // Keep document title accurate per route
  useEffect(() => {
    const activeRecipe = recipes.find((r) => r.id === selectedRecipeId);
    const titles: Record<AppView, string> = {
      home: 'AI Andaaz Se — Recipes are instructions. Traditions are stories.',
      'my-recipes': 'Your Family Recipe Collection — AI Andaaz Se',
      preserve: 'Preserve a Recipe — AI Andaaz Se',
      processing: 'Preparing Your Recipe — AI Andaaz Se',
      review: activeRecipe
        ? `Review: ${activeRecipe.title} — AI Andaaz Se`
        : 'Review Recipe — AI Andaaz Se',
      detail: activeRecipe
        ? `${activeRecipe.title} — AI Andaaz Se`
        : 'Recipe Detail — AI Andaaz Se',
    };
    document.title = titles[activeView];
  }, [activeView, recipes, selectedRecipeId]);

  const navigate = useCallback((view: AppView, opts?: { recipeId?: string; anchor?: string }) => {
    const targetPath = buildPath(view, opts?.recipeId);
    if (window.location.pathname !== targetPath) {
      window.history.pushState({}, '', targetPath);
    }
    if (opts?.recipeId) {
      setSelectedRecipeId(opts.recipeId);
    }
    setActiveView(view);

    if (view === 'home' && opts?.anchor) {
      window.setTimeout(() => {
        const el = document.getElementById(opts.anchor!);
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        } else {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      }, 40);
    } else {
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }, []);

  const handleHeaderNavigate = useCallback(
    (view: AppView, anchor?: string) => {
      navigate(view, { anchor });
    },
    [navigate]
  );

  const handleOpenProcessing = useCallback(
    (recipeId: string) => {
      const target = recipes.find((r) => r.id === recipeId) ?? recipes[0];
      if (!target) return;
      setProcessingState(processingStateForRecipe(target));
      navigate('processing', { recipeId: target.id });
    },
    [navigate, recipes]
  );

  const handleScenarioChange = useCallback((scenario: ProcessingScenario) => {
    setProcessingState((prev) => ({
      ...prev,
      scenario,
      errorMessage: undefined,
      statusMessage: undefined,
      activeStage: scenario === 'in_progress' ? 2 : prev.activeStage,
      isLiveRun: false,
    }));
  }, []);

  const handleSaveNewDraft = useCallback(
    (payload: PreserveSubmissionPayload) => {
      const newId = `recipe-${Date.now()}`;
      const imageUrl =
        payload.mediaAssets.find((a) => a.type === 'photos' && a.previewUrl)?.previewUrl ||
        getCategoryImage(payload.category);

      const draftRecipe: RecipeRecord = {
        id: newId,
        title: payload.title,
        familyMember: payload.familyMember,
        region: payload.region,
        category: payload.category,
        recordingLanguage: payload.recordingLanguage,
        otherLanguageDetail: payload.otherLanguageDetail,
        imageUrl,
        imageAlt: `${payload.title} family recipe photograph`,
        submittedMedia: payload.mediaTypes,
        mediaAssets: payload.mediaAssets,
        createdAt: new Date().toISOString().slice(0, 10),
        status: 'draft',
        isSample: false,
        familyStory: payload.familyStory,
        handwrittenNote: '',
        rawNotes: payload.notes,
        originalConversation: [],
        ingredients: [],
        steps: [],
        techniques: [],
        sensoryCues: [],
      };

      setRecipes((prev) => [draftRecipe, ...prev]);
      setCollectionNotice(
        payload.mediaAssets.length > 0
          ? `"${payload.title}" draft text saved locally in this browser. Selected media previews are temporary until the backend is connected.`
          : `"${payload.title}" saved as a draft locally in this browser.`
      );
      navigate('my-recipes');
    },
    [navigate]
  );

  const runLiveProcessing = useCallback(
    async (payload: PreserveSubmissionPayload, existingId?: string) => {
      const existingLocalRecipe = existingId
        ? recipes.find((recipe) => recipe.id === existingId)
        : undefined;
      const backendRecipe = existingId
        ? await getRecipe(existingId)
        : await createRecipe({ recipe_name: payload.title });
      const recipeId = backendRecipe.recipe_id;
      selectedMediaByRecipeRef.current.set(recipeId, payload.mediaFiles);
      for (const asset of existingLocalRecipe?.mediaAssets || []) {
        const key = `${recipeId}:${asset.id}`;
        if (asset.objectKey) uploadedObjectKeysRef.current.set(key, asset.objectKey);
        if (asset.registeredAsset) registeredAssetsRef.current.set(key, asset.registeredAsset);
      }
      const imageUrl =
        payload.mediaAssets.find((a) => a.type === 'photos' && a.previewUrl)?.previewUrl ||
        getCategoryImage(payload.category);

      const baseRecord: RecipeRecord = {
        id: recipeId,
        title: payload.title,
        familyMember: payload.familyMember,
        region: payload.region,
        category: payload.category,
        recordingLanguage: payload.recordingLanguage,
        otherLanguageDetail: payload.otherLanguageDetail,
        imageUrl,
        imageAlt: `${payload.title} family recipe photograph`,
        submittedMedia: payload.mediaTypes,
        mediaAssets: payload.mediaAssets.map((asset) => {
          const prior = existingLocalRecipe?.mediaAssets.find((saved) => saved.id === asset.id);
          return {
            ...asset,
            ...prior,
            uploadStatus: prior?.uploadStatus || 'pending',
            objectKey: prior?.objectKey,
            uploadError: prior?.uploadError,
            registrationStatus: prior?.registrationStatus || 'pending',
            registrationError: prior?.registrationError,
            registeredAsset: prior?.registeredAsset,
          };
        }),
        createdAt: new Date().toISOString().slice(0, 10),
        status: 'draft',
        isSample: false,
        familyStory: payload.familyStory,
        handwrittenNote: '',
        rawNotes: payload.notes,
        originalConversation: [],
        ingredients: [],
        steps: [],
        techniques: [],
        sensoryCues: [],
      };

      setRecipes((prev) => {
        return [baseRecord, ...prev.filter((recipe) => recipe.id !== recipeId)];
      });

      const updateAsset = (assetId: string, changes: Partial<RecipeRecord['mediaAssets'][number]>) => {
        setRecipes((current) => current.map((recipe) => recipe.id !== recipeId ? recipe : {
          ...recipe,
          mediaAssets: recipe.mediaAssets.map((asset) => asset.id === assetId ? { ...asset, ...changes } : asset),
        }));
      };

      const failedUploads: string[] = [];
      let successfulUploads = 0;
      for (const selected of payload.mediaFiles) {
        const previousObjectKey = uploadedObjectKeysRef.current.get(`${recipeId}:${selected.assetId}`);
        if (previousObjectKey) {
          updateAsset(selected.assetId, { uploadStatus: 'uploaded', objectKey: previousObjectKey });
          successfulUploads += 1;
          continue;
        }
        updateAsset(selected.assetId, { uploadStatus: 'uploading', uploadError: undefined });
        try {
          const signedUpload = await presignUpload({
            filename: selected.name,
            content_type: selected.mimeType,
            size_bytes: selected.file.size,
          });
          await uploadFileToS3(selected.file, signedUpload);
          updateAsset(selected.assetId, {
            uploadStatus: 'uploaded',
            objectKey: signedUpload.object_key,
            uploadError: undefined,
            registrationStatus: 'pending',
            registrationError: undefined,
          });
          uploadedObjectKeysRef.current.set(`${recipeId}:${selected.assetId}`, signedUpload.object_key);
          successfulUploads += 1;
        } catch (error) {
          const message = error instanceof ApiError
            ? `${error.code ? `${error.code}: ` : ''}${error.message}`
            : error instanceof Error ? error.message : 'Upload failed.';
          updateAsset(selected.assetId, { uploadStatus: 'failed', uploadError: message });
          failedUploads.push(`${selected.name}: ${message}`);
        }
      }

      const failedRegistrations: string[] = [];
      let successfulRegistrations = 0;
      for (const selected of payload.mediaFiles) {
        const registrationKey = `${recipeId}:${selected.assetId}`;
        const previousRegistration = registeredAssetsRef.current.get(registrationKey)
          || existingLocalRecipe?.mediaAssets.find((asset) => asset.id === selected.assetId)?.registeredAsset;
        if (previousRegistration) {
          updateAsset(selected.assetId, { registrationStatus: 'registered', registeredAsset: previousRegistration });
          successfulRegistrations += 1;
          continue;
        }

        const objectKey = uploadedObjectKeysRef.current.get(registrationKey)
          || existingLocalRecipe?.mediaAssets.find((asset) => asset.id === selected.assetId)?.objectKey;
        if (!objectKey) continue;

        updateAsset(selected.assetId, { registrationStatus: 'registering', registrationError: undefined });
        try {
          let registeredAsset;
          try {
            registeredAsset = await registerRecipeAsset(recipeId, {
              object_key: objectKey,
              original_filename: selected.name,
            });
          } catch (error) {
            // Recover a successful server-side registration if the response was lost.
            if (!(error instanceof ApiError) || error.code !== 'asset_already_registered') throw error;
            const existingAssets = await getRecipeAssets(recipeId);
            registeredAsset = existingAssets.find(
              (asset) => asset.object_key === objectKey && asset.original_filename === selected.name
            );
            if (!registeredAsset) throw error;
          }
          registeredAssetsRef.current.set(registrationKey, registeredAsset);
          updateAsset(selected.assetId, {
            registrationStatus: 'registered',
            registrationError: undefined,
            registeredAsset,
          });
          successfulRegistrations += 1;
        } catch (error) {
          const message = error instanceof ApiError
            ? `${error.code ? `${error.code}: ` : ''}${error.message}`
            : error instanceof Error ? error.message : 'Asset registration failed.';
          updateAsset(selected.assetId, { registrationStatus: 'failed', registrationError: message });
          failedRegistrations.push(`${selected.name}: ${message}`);
        }
      }

      const total = payload.mediaFiles.length;
      const issues = [
        ...failedUploads.map((message) => `Upload failed: ${message}`),
        ...failedRegistrations.map((message) => `Registration failed: ${message}`),
      ];
      const processingWarnings = issues;
      if (successfulRegistrations === 0) {
        const message = `Recipe saved, but no media assets were registered; processing was not started.${issues.length ? ` ${issues.join(' | ')}` : ''}`;
        setRecipes((current) => current.map((recipe) => recipe.id === recipeId
          ? { ...recipe, processingWarnings, processingJobStatus: 'not_started', processingErrorMessage: message }
          : recipe));
        setCollectionNotice(message);
        navigate('my-recipes');
        return;
      }

      setRecipes((current) => current.map((recipe) => recipe.id === recipeId
        ? { ...recipe, processingWarnings, processingErrorCode: undefined, processingErrorMessage: undefined }
        : recipe));

      try {
        let accepted: RecipeProcessingAccepted;
        const previousJob = existingLocalRecipe?.processingJobId
          && isActiveProcessingStatus(existingLocalRecipe.processingJobStatus)
          ? existingLocalRecipe
          : undefined;
        if (previousJob?.processingJobId) {
          accepted = {
            job_id: previousJob.processingJobId,
            recipe_id: recipeId,
            status: previousJob.processingJobStatus || 'processing',
            status_url: previousJob.processingStatusUrl || '',
          };
        } else {
          accepted = await startRecipeProcessing(recipeId);
        }
        const scenario = scenarioForStatus(accepted.status);
        const stage = isActiveProcessingStatus(accepted.status) ? 'queued' : accepted.status;
        setRecipes((current) => current.map((recipe) => recipe.id === recipeId ? {
          ...recipe,
          status: isActiveProcessingStatus(accepted.status) ? 'processing' : recipe.status,
          processingJobId: accepted.job_id,
          processingJobStatus: accepted.status,
          processingJobStage: stage,
          processingStatusUrl: accepted.status_url,
          processingWarnings,
          processingErrorCode: undefined,
          processingErrorMessage: undefined,
        } : recipe));
        setProcessingState({
          recipeId,
          recipeTitle: payload.title,
          recipeImageUrl: imageUrl,
          recipeImageAlt: baseRecord.imageAlt,
          submittedMedia: payload.mediaTypes,
          scenario,
          activeStage: 1,
          failedStage: 2,
          statusMessage: describeBackendStage(stage, accepted.status),
          isLiveRun: isActiveProcessingStatus(accepted.status),
          jobId: accepted.job_id,
          backendStatus: accepted.status,
          backendStage: stage,
          statusUrl: accepted.status_url,
          warnings: processingWarnings,
        });
        navigate('processing', { recipeId });
      } catch (error) {
        const message = error instanceof ApiError ? error.message : 'Unable to start backend processing.';
        setRecipes((current) => current.map((recipe) => recipe.id === recipeId ? {
          ...recipe,
          processingWarnings,
          processingErrorCode: error instanceof ApiError ? error.code : undefined,
          processingErrorMessage: message,
        } : recipe));
        setProcessingState({
          recipeId,
          recipeTitle: payload.title,
          recipeImageUrl: imageUrl,
          recipeImageAlt: baseRecord.imageAlt,
          submittedMedia: payload.mediaTypes,
          scenario: 'failed',
          activeStage: 1,
          failedStage: 1,
          errorMessage: message,
          isLiveRun: false,
          warnings: processingWarnings,
        });
        navigate('processing', { recipeId });
      }
    },
    [navigate, recipes]
  );

  const handleRetryProcessing = useCallback(() => {
    const recipe = recipes.find((item) => item.id === processingState.recipeId);
    if (!recipe) return;
    if (recipe.processingJobId && isActiveProcessingStatus(recipe.processingJobStatus)) {
      setProcessingState((current) => ({ ...current, pollingError: undefined, isLiveRun: true }));
      setPollingEpoch((value) => value + 1);
      return;
    }
    const registeredCount = recipe.mediaAssets.filter((asset) => asset.registrationStatus === 'registered' || asset.registeredAsset).length;
    if (registeredCount === 0) {
      setProcessingState((current) => ({ ...current, errorMessage: 'No registered media assets are available to process.' }));
      return;
    }
    void startRecipeProcessing(recipe.id).then((accepted) => {
      setRecipes((current) => current.map((item) => item.id !== recipe.id ? item : {
        ...item,
        status: isActiveProcessingStatus(accepted.status) ? 'processing' : item.status,
        processingJobId: accepted.job_id,
        processingJobStatus: accepted.status,
        processingJobStage: 'queued',
        processingStatusUrl: accepted.status_url,
        processingErrorCode: undefined,
        processingErrorMessage: undefined,
      }));
      setProcessingState((current) => ({
        ...current,
        scenario: scenarioForStatus(accepted.status),
        jobId: accepted.job_id,
        backendStatus: accepted.status,
        backendStage: 'queued',
        statusUrl: accepted.status_url,
        statusMessage: describeBackendStage('queued', accepted.status),
        errorMessage: undefined,
        errorCode: undefined,
        pollingError: undefined,
        isLiveRun: isActiveProcessingStatus(accepted.status),
      }));
      setPollingEpoch((value) => value + 1);
    }).catch((error: unknown) => {
      setProcessingState((current) => ({
        ...current,
        scenario: 'failed',
        errorMessage: error instanceof ApiError ? error.message : 'Unable to restart backend processing.',
        isLiveRun: false,
      }));
    });
  }, [processingState.recipeId, recipes]);

  const handleResumePolling = useCallback(() => {
    setProcessingState((current) => ({ ...current, pollingError: undefined }));
    setPollingEpoch((value) => value + 1);
  }, []);

  const handleSaveDraftUpdate = useCallback((updated: RecipeRecord) => {
    setRecipes((prev) => prev.map((r) => {
      if (r.id !== updated.id) return r;
      const edited = new Set(r.localEditedFields || []);
      if (updated.title !== r.title) edited.add('title');
      if (JSON.stringify(updated.ingredients) !== JSON.stringify(r.ingredients)) edited.add('ingredients');
      if (JSON.stringify(updated.steps) !== JSON.stringify(r.steps)) edited.add('steps');
      return { ...updated, localEditedFields: [...edited] };
    }));
  }, []);

  const handleVerifyAndSave = useCallback(
    (verified: RecipeRecord) => {
      setRecipes((prev) => prev.map((r) => {
        if (r.id !== verified.id) return r;
        const edited = new Set(r.localEditedFields || []);
        if (verified.title !== r.title) edited.add('title');
        if (JSON.stringify(verified.ingredients) !== JSON.stringify(r.ingredients)) edited.add('ingredients');
        if (JSON.stringify(verified.steps) !== JSON.stringify(r.steps)) edited.add('steps');
        return { ...verified, localEditedFields: [...edited] };
      }));
      navigate('detail', { recipeId: verified.id });
    },
    [navigate]
  );

  const handleDeleteRecipe = useCallback(
    (recipeId: string) => {
      setRecipes((prev) => prev.filter((r) => r.id !== recipeId));
      navigate('my-recipes');
    },
    [navigate]
  );

  const selectedRecipe = selectedRecipeId
    ? recipes.find((r) => r.id === selectedRecipeId)
    : undefined;

  const isMissingRouteRecipe =
    (activeView === 'detail' || activeView === 'review' || activeView === 'processing') &&
    (!selectedRecipeId || !recipes.some((r) => r.id === selectedRecipeId));

  return (
    <div className="min-h-screen flex flex-col bg-surface text-on-surface">
      <Header activeView={activeView} onNavigate={handleHeaderNavigate} />

      {activeView === 'home' && (
        <HomeView
          onNavigate={(view, anchor) => navigate(view, { anchor })}
          onExploreFeaturedRecipe={() =>
            navigate('detail', { recipeId: SEED_RECIPES[0].id })
          }
        />
      )}

      {activeView === 'my-recipes' && (
        <MyRecipesView
          recipes={recipes}
          notice={collectionNotice}
          onDismissNotice={() => setCollectionNotice('')}
          onOpenRecipeDetail={(id) => navigate('detail', { recipeId: id })}
          onOpenRecipeReview={(id) => navigate('review', { recipeId: id })}
          onViewProcessing={handleOpenProcessing}
          onPreserveNew={() => navigate('preserve')}
        />
      )}

      {activeView === 'preserve' && (
        <PreserveRecipeView
          onGenerate={(payload) => runLiveProcessing(payload)}
          onSaveDraft={handleSaveNewDraft}
          onCancel={() => navigate('my-recipes')}
        />
      )}

      {isMissingRouteRecipe && (
        <RecipeNotFoundView
          missingId={selectedRecipeId || undefined}
          onBackToCollection={() => navigate('my-recipes')}
          onGoHome={() => navigate('home')}
        />
      )}

      {!isMissingRouteRecipe && activeView === 'processing' && (
        <ProcessingView
          state={processingState}
          onScenarioChange={handleScenarioChange}
          onRetry={handleRetryProcessing}
          onResumePolling={handleResumePolling}
          onReviewRecipe={() => navigate('review', { recipeId: processingState.recipeId })}
          onGoToMyRecipes={() => navigate('my-recipes')}
          onPreserveAnother={() => navigate('preserve')}
        />
      )}

      {!isMissingRouteRecipe && activeView === 'review' && selectedRecipe && (
        <RecipeReviewView
          key={selectedRecipe.id}
          recipe={selectedRecipe}
          onSaveDraft={handleSaveDraftUpdate}
          onVerifyAndSave={handleVerifyAndSave}
          onDelete={handleDeleteRecipe}
          onBackToRecipes={() => navigate('my-recipes')}
        />
      )}

      {!isMissingRouteRecipe && activeView === 'detail' && selectedRecipe && (
        <RecipeDetailView
          recipe={selectedRecipe}
          onBackToCollection={() => navigate('my-recipes')}
          onEditRecipe={() => navigate('review', { recipeId: selectedRecipe.id })}
          onViewProcessing={() => handleOpenProcessing(selectedRecipe.id)}
        />
      )}

      <Footer
        brandName="AI Andaaz Se"
        onNavigate={handleHeaderNavigate}
        onOpenPrivacy={() => setPrivacyOpen(true)}
      />

      <PrivacyModal open={privacyOpen} onClose={() => setPrivacyOpen(false)} />
    </div>
  );
}
