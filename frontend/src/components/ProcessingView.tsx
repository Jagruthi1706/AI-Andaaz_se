import type {
  MediaType,
  ProcessingScenario,
  ProcessingStageId,
  ProcessingState,
  StageStatus,
} from '../types/recipe';
import { RecipeImage } from './RecipeImage';

interface ProcessingViewProps {
  state: ProcessingState;
  onScenarioChange: (scenario: ProcessingScenario) => void;
  onRetry: () => void;
  onResumePolling: () => void;
  onReviewRecipe: () => void;
  onGoToMyRecipes: () => void;
  onPreserveAnother: () => void;
}

const STAGE_DEFINITIONS: Array<{
  id: ProcessingStageId;
  eyebrow: string;
  title: string;
  description: string;
}> = [
  {
    id: 1,
    eyebrow: 'Stage 01',
    title: 'Uploading your memories',
    description: 'Preparing and transferring your recordings and photographs.',
  },
  {
    id: 2,
    eyebrow: 'Stage 02',
    title: 'Understanding the conversation',
    description: 'Listening to the original words and identifying the cooking instructions.',
  },
  {
    id: 3,
    eyebrow: 'Stage 03',
    title: 'Identifying ingredients',
    description: 'Recognising ingredients, quantities and their original expressions.',
  },
  {
    id: 4,
    eyebrow: 'Stage 04',
    title: 'Reconstructing cooking steps',
    description: 'Organising the cooking process while preserving sensory details.',
  },
  {
    id: 5,
    eyebrow: 'Stage 05',
    title: 'Preparing your recipe',
    description: 'Bringing everything together into an editable family recipe.',
  },
];

const MEDIA_META: Record<MediaType, { icon: string; label: string; iconColor: string }> = {
  audio: { icon: 'mic', label: 'Audio recording', iconColor: 'text-forest-green' },
  video: { icon: 'videocam', label: 'Cooking video', iconColor: 'text-sage-text' },
  photos: { icon: 'photo_camera', label: 'Photographs', iconColor: 'text-burnt-copper-hover' },
};

const LOOK_FOR_CATEGORIES = [
  {
    icon: 'record_voice_over',
    iconColor: 'text-forest-green',
    title: 'Original conversation',
    desc: 'Spoken expressions in their natural language',
  },
  {
    icon: 'eco',
    iconColor: 'text-sage-text',
    title: 'Ingredients',
    desc: 'Staples, spices, and regional names mentioned',
  },
  {
    icon: 'local_fire_department',
    iconColor: 'text-burnt-copper-hover',
    title: 'Techniques',
    desc: 'Tempering, slow simmering, and hand methods',
  },
  {
    icon: 'air',
    iconColor: 'text-forest-green',
    title: 'Aroma and texture',
    desc: 'Visual, sound, and fragrance cues from the kitchen',
  },
  {
    icon: 'help_outline',
    iconColor: 'text-burnt-copper-hover',
    title: 'Uncertain quantities',
    desc: 'Approximate measures flagged for your review',
  },
];

function getStageStatus(
  stageId: ProcessingStageId,
  scenario: ProcessingScenario,
  activeStage: ProcessingStageId,
  failedStage: ProcessingStageId
): StageStatus {
  if (scenario === 'completed' || scenario === 'partially_completed') return 'completed';
  if (scenario === 'failed') {
    if (stageId < failedStage) return 'completed';
    if (stageId === failedStage) return 'failed';
    return 'waiting';
  }
  if (stageId < activeStage) return 'completed';
  if (stageId === activeStage) return 'in_progress';
  return 'waiting';
}

export function ProcessingView({
  state,
  onScenarioChange,
  onRetry,
  onResumePolling,
  onReviewRecipe,
  onGoToMyRecipes,
  onPreserveAnother,
}: ProcessingViewProps) {
  const activeStageDef =
    STAGE_DEFINITIONS.find((s) => s.id === state.activeStage) ?? STAGE_DEFINITIONS[1];

  const scenarioOptions: Array<{ id: ProcessingScenario; label: string }> = [
    { id: 'in_progress', label: 'In Progress' },
    { id: 'completed', label: 'Completed' },
    { id: 'partially_completed', label: 'Partially completed' },
    { id: 'failed', label: 'Failed' },
  ];

  return (
    <main className="flex-1">
      {/* Main Introduction & Submitted Media Summary (Soft White) */}
      <section className="bg-soft-white border-b border-outline py-section-sm">
        <div className="max-w-[1100px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-xl">
          <div className="grid grid-cols-1 md:grid-cols-12 gap-gutter-xl items-center">
            <div className="md:col-span-4">
              <div className="rounded-lg overflow-hidden border border-outline-strong bg-stone-grey aspect-[4/3]">
                <RecipeImage src={state.recipeImageUrl} alt={state.recipeImageAlt} />
              </div>
            </div>

            <div className="md:col-span-8 flex flex-col gap-gutter-md">
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                <div className="flex items-center gap-gutter-sm">
                  <span className="w-8 h-px bg-muted-sage shrink-0" aria-hidden="true" />
                  <span className="font-label text-label-sm uppercase text-sage-text">
                    Preserving Family Heritage
                  </span>
                </div>

                {/* Development-only UI state preview switcher (hidden in production builds) */}
                {import.meta.env.DEV && !state.isLiveRun && (
                  <div
                    role="group"
                    aria-label="Development only processing UI state preview"
                    className="inline-flex flex-wrap items-center gap-1 p-1 rounded-sm bg-stone-grey border border-dashed border-outline-strong"
                  >
                    <span className="px-2 font-label text-label-sm text-muted-charcoal">
                      Dev Preview Only:
                    </span>
                    {scenarioOptions.map((opt) => {
                      const active = state.scenario === opt.id;
                      return (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => onScenarioChange(opt.id)}
                          aria-pressed={active}
                          className={`px-2.5 py-1 rounded-xs font-label text-label-sm whitespace-nowrap transition-colors duration-state-change cursor-pointer ${
                            active
                              ? 'bg-forest-green text-on-forest'
                              : 'text-charcoal hover:bg-soft-white'
                          }`}
                        >
                          {opt.label}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              <h1 className="font-display text-display-lg-mobile lg:text-display-lg text-charcoal text-balance">
                We&apos;re bringing your family recipe to life.
              </h1>

              <p className="font-body text-body-lg text-muted-charcoal text-pretty max-w-prose">
                Your memories are being carefully understood and transformed into a recipe worth
                preserving.
              </p>

              {/* Dynamic Recipe Title & Submitted Media Summary */}
              <div className="pt-gutter-md border-t border-outline flex flex-col sm:flex-row sm:items-center justify-between gap-gutter-md">
                <div className="flex flex-col gap-0.5">
                  <span className="font-label text-label-sm uppercase text-muted-charcoal">
                    Recipe
                  </span>
                  <h2 className="font-headline text-headline-md text-charcoal">
                    {state.recipeTitle}
                  </h2>
                </div>

                <div className="flex flex-col sm:items-end gap-1.5">
                  <span className="font-label text-label-sm uppercase text-muted-charcoal">
                    Submitted Memories
                  </span>
                  <ul
                    className="flex flex-wrap items-center gap-gutter-xs"
                    aria-label="Submitted media summary"
                  >
                    {state.submittedMedia.length > 0 ? (
                      state.submittedMedia.map((mediaType) => {
                        const meta = MEDIA_META[mediaType];
                        return (
                          <li
                            key={mediaType}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-sm bg-stone-grey/70 border border-outline-strong font-label text-label-sm text-charcoal whitespace-nowrap"
                          >
                            <span
                              className={`material-symbols-outlined text-[15px] ${meta.iconColor}`}
                              aria-hidden="true"
                            >
                              {meta.icon}
                            </span>
                            <span>{meta.label}</span>
                          </li>
                        );
                      })
                    ) : (
                      <li className="font-label text-label-sm text-muted-charcoal">
                        Written notes only
                      </li>
                    )}
                  </ul>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Processing Timeline & Supporting Details (Stone Grey) */}
      <section className="bg-stone-grey py-section-sm lg:py-section-md">
        <div className="max-w-[1100px] mx-auto px-page-margin lg:px-gutter-2xl grid grid-cols-1 lg:grid-cols-12 gap-gutter-xl items-start">
          {/* Left Column: Honest Outcome Banner + 5-Stage Processing Timeline */}
          <div className="lg:col-span-7 flex flex-col gap-gutter-xl">
            {/* In Progress Banner — NO fabricated percentage or countdown */}
            {state.scenario === 'in_progress' && (
              <div className="bg-soft-white border border-forest-green/40 rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-md">
                <div className="flex items-start justify-between gap-gutter-md">
                  <div className="flex items-center gap-gutter-sm">
                    <span className="relative flex h-3 w-3 shrink-0" aria-hidden="true">
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-forest-green opacity-60" />
                      <span className="relative inline-flex rounded-full h-3 w-3 bg-forest-green" />
                    </span>
                    <span className="font-label text-label-md text-forest-green tabular-nums">
                      {state.backendStage
                        ? `Backend status: ${state.backendStatus || 'processing'}`
                        : `Stage 0${activeStageDef.id} of 05 · ${activeStageDef.title}`}
                    </span>
                  </div>
                  <span className="font-label text-label-sm text-muted-charcoal whitespace-nowrap">
                    {state.isLiveRun ? 'Processing request' : 'Awaiting backend'}
                  </span>
                </div>

                <p className="font-body text-body-md text-charcoal text-pretty">
                  {state.statusMessage || activeStageDef.description}
                </p>

                {state.pollingError && (
                  <div className="pt-gutter-sm border-t border-outline flex flex-col gap-gutter-sm" role="status">
                    <p className="font-body text-body-sm text-burnt-copper-hover">{state.pollingError}</p>
                    <button type="button" onClick={onResumePolling} className="self-start px-gutter-md py-2 rounded-sm border border-outline-strong text-charcoal font-label text-label-sm hover:bg-stone-grey cursor-pointer">
                      Resume status checks
                    </button>
                  </div>
                )}

                {state.warnings && state.warnings.length > 0 && (
                  <ul className="pt-gutter-sm border-t border-outline list-disc pl-5 font-body text-body-sm text-muted-charcoal" aria-label="Processing warnings">
                    {state.warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}
                  </ul>
                )}

                {!state.isLiveRun && (
                  <p className="font-body text-body-sm text-muted-charcoal pt-gutter-xs border-t border-outline">
                    This screen does not fabricate progress percentages. You can preview the UI
                    states above, or open the draft for manual editing at any time.
                  </p>
                )}
              </div>
            )}

            {/* Completed Card */}
            {state.scenario === 'completed' && (
              <div className="bg-soft-white border border-muted-sage rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
                <div className="flex items-start gap-gutter-md">
                  <div className="w-11 h-11 rounded-md bg-stone-grey border border-muted-sage/50 text-sage-text flex items-center justify-center shrink-0">
                    <span className="material-symbols-outlined text-[24px]" aria-hidden="true">
                      task_alt
                    </span>
                  </div>
                  <div className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm uppercase text-sage-text">
                      Ready for Your Review
                    </span>
                    <h3 className="font-headline text-headline-md text-charcoal text-balance">
                      Your family recipe is ready for review.
                    </h3>
                    <p className="font-body text-body-md text-muted-charcoal text-pretty">
                      We&apos;ve organised the cooking memories. Now it&apos;s your turn to review,
                      edit and preserve the recipe.
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-gutter-md pt-gutter-sm border-t border-outline">
                  <button
                    type="button"
                    onClick={onReviewRecipe}
                    className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-gutter-xl py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface-card whitespace-nowrap cursor-pointer"
                  >
                    <span>Review My Recipe</span>
                  </button>
                  <button
                    type="button"
                    onClick={onPreserveAnother}
                    className="w-full sm:w-auto inline-flex items-center justify-center px-gutter-lg py-3 rounded-sm bg-soft-white border border-outline-strong text-charcoal font-label text-label-lg transition-colors duration-state-change hover:bg-stone-grey whitespace-nowrap cursor-pointer"
                  >
                    <span>Preserve Another Recipe</span>
                  </button>
                </div>
                {state.warnings && state.warnings.length > 0 && (
                  <ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal" aria-label="Processing warnings">
                    {state.warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}
                  </ul>
                )}
              </div>
            )}

            {state.scenario === 'partially_completed' && (
              <div role="status" className="bg-soft-white border border-burnt-copper/60 rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
                <div className="flex items-start gap-gutter-md">
                  <div className="w-11 h-11 rounded-md bg-stone-grey border border-burnt-copper/40 text-burnt-copper-hover flex items-center justify-center shrink-0">
                    <span className="material-symbols-outlined text-[24px]" aria-hidden="true">warning</span>
                  </div>
                  <div className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm uppercase text-burnt-copper-hover">Partially completed</span>
                    <h3 className="font-headline text-headline-md text-charcoal">Some information is ready for review.</h3>
                    <p className="font-body text-body-md text-muted-charcoal">The backend finished with partial results. This screen does not add or infer recipe details.</p>
                  </div>
                </div>
                {state.warnings && state.warnings.length > 0 && <ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal">{state.warnings.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}</ul>}
                {state.errorMessage && <p className="font-body text-body-sm text-burnt-copper-hover">{state.errorMessage}</p>}
                <div className="flex flex-wrap items-center gap-gutter-sm pt-gutter-sm border-t border-outline">
                  <button type="button" onClick={onReviewRecipe} className="w-full sm:w-auto inline-flex items-center justify-center px-gutter-xl py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg hover:bg-primary-hover cursor-pointer">Review available information</button>
                  <button type="button" onClick={onGoToMyRecipes} className="w-full sm:w-auto inline-flex items-center justify-center px-gutter-lg py-3 rounded-sm bg-soft-white border border-outline-strong text-charcoal font-label text-label-lg hover:bg-stone-grey cursor-pointer">Return to My Recipes</button>
                </div>
              </div>
            )}

            {/* Failed Card */}
            {state.scenario === 'failed' && (
              <div
                role="alert"
                className="bg-soft-white border border-burnt-copper rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg"
              >
                <div className="flex items-start gap-gutter-md">
                  <div className="w-11 h-11 rounded-md bg-stone-grey border border-burnt-copper/40 text-burnt-copper-hover flex items-center justify-center shrink-0">
                    <span className="material-symbols-outlined text-[24px]" aria-hidden="true">
                      error_outline
                    </span>
                  </div>
                  <div className="flex flex-col gap-gutter-xs">
                    <span className="font-label text-label-sm uppercase text-burnt-copper-hover">
                      Processing Interrupted
                    </span>
                    <h3 className="font-headline text-headline-md text-charcoal text-balance">
                      We couldn&apos;t complete the recipe just yet.
                    </h3>
                    <p className="font-body text-body-md text-muted-charcoal text-pretty">
                      {state.errorMessage ||
                        'Something interrupted the process before completion. Your draft remains saved in your browser so you can retry or review it manually.'}
                    </p>
                    {state.errorCode && <p className="font-label text-label-sm text-burnt-copper-hover">Error code: {state.errorCode}</p>}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-gutter-sm pt-gutter-sm border-t border-outline">
                  <button
                    type="button"
                    onClick={onRetry}
                    className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-gutter-xl py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change hover:bg-primary-hover whitespace-nowrap cursor-pointer"
                  >
                    <span>Try Again</span>
                  </button>

                  <button
                    type="button"
                    onClick={onReviewRecipe}
                    className="w-full sm:w-auto inline-flex items-center justify-center px-gutter-lg py-3 rounded-sm bg-forest-green text-on-forest font-label text-label-lg transition-colors duration-state-change hover:bg-forest-green-hover whitespace-nowrap cursor-pointer"
                  >
                    <span>Review Manually</span>
                  </button>

                  <button
                    type="button"
                    onClick={onGoToMyRecipes}
                    className="w-full sm:w-auto inline-flex items-center justify-center px-gutter-lg py-3 rounded-sm bg-soft-white border border-outline-strong text-charcoal font-label text-label-lg transition-colors duration-state-change hover:bg-stone-grey whitespace-nowrap cursor-pointer"
                  >
                    <span>Return to My Recipes</span>
                  </button>
                </div>
              </div>
            )}

            {/* 5-Stage Processing Timeline */}
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
              <div className="flex items-center justify-between gap-gutter-sm pb-gutter-md border-b border-outline">
                <div className="flex flex-col gap-0.5">
                  <span className="font-label text-label-sm uppercase text-sage-text">
                    Processing Timeline
                  </span>
                  <h3 className="font-headline text-headline-sm text-charcoal">
                    From memory to family recipe
                  </h3>
                </div>
                <span className="font-label text-label-sm text-muted-charcoal tabular-nums whitespace-nowrap">
                  {state.backendStage ? `Backend stage: ${state.backendStage.replaceAll('_', ' ')}` : '5 stages'}
                </span>
              </div>

              <ol className="flex flex-col gap-gutter-md">
                {(state.backendStage ? [{
                  id: state.activeStage,
                  eyebrow: `Backend · ${state.backendStatus || 'status'}`,
                  title: state.backendStage.replaceAll('_', ' '),
                  description: state.statusMessage || 'The backend reported this processing stage.',
                }] : STAGE_DEFINITIONS).map((stage) => {
                  const status = getStageStatus(
                    stage.id,
                    state.scenario,
                    state.activeStage,
                    state.failedStage
                  );

                  let itemClasses = 'border-outline bg-soft-white';
                  let iconWrapClasses = 'bg-stone-grey/60 text-muted-charcoal';
                  let iconName = 'schedule';
                  let eyebrowClasses = 'text-muted-charcoal';
                  let pillClasses = 'bg-stone-grey/60 text-muted-charcoal';
                  let pillLabel = 'Waiting';
                  let titleClasses = 'text-muted-charcoal';
                  let descClasses = 'text-muted-charcoal';

                  if (status === 'completed') {
                    itemClasses = 'border-muted-sage/60 bg-stone-grey/35';
                    iconWrapClasses = 'bg-muted-sage/20 text-sage-text';
                    iconName = 'check_circle';
                    eyebrowClasses = 'text-sage-text';
                    pillClasses = 'bg-muted-sage/20 text-sage-text';
                    pillLabel = 'Completed';
                    titleClasses = 'text-charcoal';
                    descClasses = 'text-muted-charcoal';
                  } else if (status === 'in_progress') {
                    itemClasses = 'border-forest-green bg-forest-green';
                    iconWrapClasses =
                      'bg-forest-green-hover text-copper-highlight border border-forest-green-border';
                    iconName = 'graphic_eq';
                    eyebrowClasses = 'text-copper-highlight';
                    pillClasses =
                      'bg-forest-green-hover text-on-forest border border-forest-green-border';
                    pillLabel = 'In progress';
                    titleClasses = 'text-on-forest';
                    descClasses = 'text-on-forest-muted';
                  } else if (status === 'failed') {
                    itemClasses = 'border-burnt-copper bg-soft-white';
                    iconWrapClasses = 'bg-burnt-copper/10 text-burnt-copper-hover';
                    iconName = 'error_outline';
                    eyebrowClasses = 'text-burnt-copper-hover';
                    pillClasses = 'bg-burnt-copper/10 text-burnt-copper-hover';
                    pillLabel = 'Failed';
                    titleClasses = 'text-charcoal';
                    descClasses = 'text-muted-charcoal';
                  }

                  return (
                    <li
                      key={stage.id}
                      className={`rounded-md border p-gutter-md flex items-start gap-gutter-md transition-colors duration-state-change ${itemClasses}`}
                    >
                      <div
                        className={`w-9 h-9 rounded-sm flex items-center justify-center shrink-0 mt-0.5 ${iconWrapClasses}`}
                      >
                        <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
                          {iconName}
                        </span>
                      </div>
                      <div className="flex-1 min-w-0 flex flex-col gap-1">
                        <div className="flex flex-wrap items-center justify-between gap-gutter-xs">
                          <span
                            className={`font-label text-label-sm uppercase tabular-nums ${eyebrowClasses}`}
                          >
                            {stage.eyebrow}
                          </span>
                          <span
                            className={`font-label text-label-sm px-2 py-0.5 rounded-xs inline-flex items-center gap-1.5 whitespace-nowrap ${pillClasses}`}
                          >
                            {status === 'in_progress' && (
                              <span
                                className="w-1.5 h-1.5 rounded-full bg-copper-highlight animate-pulse"
                                aria-hidden="true"
                              />
                            )}
                            <span>{pillLabel}</span>
                          </span>
                        </div>
                        <h4 className={`font-headline text-headline-sm ${titleClasses}`}>
                          {stage.title}
                        </h4>
                        <p className={`font-body text-body-sm text-pretty ${descClasses}`}>
                          {stage.description}
                        </p>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </div>
          </div>

          {/* Right Column: Live Details & Trust Message */}
          <aside className="lg:col-span-5 flex flex-col gap-gutter-xl">
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
              <div className="flex flex-col gap-gutter-xs pb-gutter-md border-b border-outline">
                <span className="font-label text-label-sm uppercase text-sage-text">
                  What We Look For
                </span>
                <h3 className="font-headline text-headline-sm text-charcoal">
                  Preserving every little detail
                </h3>
                <p className="font-body text-body-sm text-muted-charcoal text-pretty">
                  These memory categories are identified and prepared for your review.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-1 gap-gutter-sm">
                {LOOK_FOR_CATEGORIES.map((cat, idx) => (
                  <div
                    key={cat.title}
                    className={`rounded-md border border-outline bg-stone-grey/35 p-gutter-md flex items-center gap-gutter-md ${
                      idx === LOOK_FOR_CATEGORIES.length - 1 ? 'sm:col-span-2 lg:col-span-1' : ''
                    }`}
                  >
                    <div
                      className={`w-9 h-9 rounded-sm bg-soft-white border border-outline-strong flex items-center justify-center shrink-0 ${cat.iconColor}`}
                    >
                      <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                        {cat.icon}
                      </span>
                    </div>
                    <div className="flex flex-col gap-0.5 min-w-0">
                      <span className="font-label text-label-md text-charcoal">{cat.title}</span>
                      <span className="font-body text-body-sm text-muted-charcoal">{cat.desc}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-forest-green border border-forest-green-border rounded-lg p-gutter-xl text-on-forest flex flex-col gap-gutter-md">
              <div className="flex items-center gap-gutter-sm">
                <span
                  className="material-symbols-outlined text-[22px] text-copper-highlight shrink-0"
                  aria-hidden="true"
                >
                  verified_user
                </span>
                <h3 className="font-headline text-headline-sm text-on-forest">
                  Nothing gets lost in translation.
                </h3>
              </div>
              <p className="font-body text-body-md text-on-forest-muted text-pretty">
                We preserve your family&apos;s original expressions and flag anything that needs
                confirmation. AI will never silently invent missing measurements.
              </p>
            </div>
          </aside>
        </div>
      </section>
    </main>
  );
}
