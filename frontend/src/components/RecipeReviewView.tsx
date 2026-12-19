import { useEffect, useMemo, useRef, useState } from 'react';
import type {
  ConfirmationStatus,
  CookingStep,
  Ingredient,
  RecipeCategory,
  RecipeRecord,
} from '../types/recipe';
import { EvidenceReferences } from './EvidenceReferences';
import { GeneratedRecipeNotices } from './GeneratedRecipeNotices';

interface RecipeReviewViewProps {
  recipe: RecipeRecord;
  onSaveDraft: (updated: RecipeRecord) => void;
  onVerifyAndSave: (updated: RecipeRecord) => void;
  onDelete: (recipeId: string) => void;
  onBackToRecipes: () => void;
}

const CATEGORIES: RecipeCategory[] = [
  'Mains',
  'Breakfast',
  'Sweets',
  'Beverages',
  'Seasonal',
  'Sides',
];

const CONFIRMATION_LABELS: Record<ConfirmationStatus, string> = {
  confirmed: 'Confirmed',
  needs_confirmation: 'Needs confirmation',
  ai_interpretation: 'AI interpretation',
  not_specified: 'Not specified',
};

const CONFIRMATION_COLORS: Record<ConfirmationStatus, string> = {
  confirmed: 'text-sage-text',
  needs_confirmation: 'text-burnt-copper-hover',
  ai_interpretation: 'text-forest-green',
  not_specified: 'text-muted-charcoal',
};

export function RecipeReviewView({
  recipe,
  onSaveDraft,
  onVerifyAndSave,
  onDelete,
  onBackToRecipes,
}: RecipeReviewViewProps) {
  const [draft, setDraft] = useState<RecipeRecord>(recipe);
  const [mobileTab, setMobileTab] = useState<'memory' | 'structured'>('structured');
  const [feedback, setFeedback] = useState('');
  const [validationError, setValidationError] = useState('');
  const [confirmModalOpen, setConfirmModalOpen] = useState(false);
  const [confirmChecked, setConfirmChecked] = useState(false);
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);
  const locallyEdited = useRef(new Set<string>());

  useEffect(() => {
    setDraft((previous) => ({
      ...recipe,
      title: locallyEdited.current.has('title') ? previous.title : recipe.title,
      familyMember: locallyEdited.current.has('familyMember') ? previous.familyMember : recipe.familyMember,
      category: locallyEdited.current.has('category') ? previous.category : recipe.category,
      familyStory: locallyEdited.current.has('familyStory') ? previous.familyStory : recipe.familyStory,
      ingredients: locallyEdited.current.has('ingredients') ? previous.ingredients : recipe.ingredients,
      steps: locallyEdited.current.has('steps') ? previous.steps : recipe.steps,
    }));
  }, [recipe]);

  const audioAssets = useMemo(
    () => draft.mediaAssets.filter((a) => a.type === 'audio' && a.previewUrl),
    [draft.mediaAssets]
  );
  const videoAssets = useMemo(
    () => draft.mediaAssets.filter((a) => a.type === 'video' && a.previewUrl),
    [draft.mediaAssets]
  );
  const photoAssets = useMemo(
    () => draft.mediaAssets.filter((a) => a.type === 'photos' && a.previewUrl),
    [draft.mediaAssets]
  );
  const mediaNames = useMemo(() => new Map(draft.mediaAssets.map((asset) => [asset.registeredAsset?.sample_id || asset.id, asset.name])), [draft.mediaAssets]);
  const markEdited = (field: string) => { locallyEdited.current.add(field); };

  const needsReviewCount = useMemo(
    () =>
      draft.ingredients.filter((i) => i.confirmationStatus === 'needs_confirmation').length +
      draft.steps.filter((s) => s.confirmationStatus === 'needs_confirmation').length,
    [draft.ingredients, draft.steps]
  );

  const notSpecifiedCount = useMemo(
    () => draft.ingredients.filter((i) => i.confirmationStatus === 'not_specified').length,
    [draft.ingredients]
  );

  const showFeedback = (msg: string) => {
    setFeedback(msg);
    window.setTimeout(() => setFeedback(''), 2800);
  };

  // Ingredient helpers
  const updateIngredient = <K extends keyof Ingredient>(
    id: string,
    field: K,
    value: Ingredient[K]
  ) => {
    markEdited('ingredients');
    setDraft((prev) => ({
      ...prev,
      ingredients: prev.ingredients.map((ing) => (ing.id === id ? { ...ing, [field]: value } : ing)),
    }));
  };

  const addIngredient = () => {
    markEdited('ingredients');
    setDraft((prev) => ({
      ...prev,
      ingredients: [
        ...prev.ingredients,
        {
          id: `ing-${Date.now()}`,
          name: '',
          quantity: 'Not specified',
          unit: '',
          originalExpression: '',
          confirmationStatus: 'needs_confirmation',
          confidenceNote: 'Added during family review.',
        },
      ],
    }));
  };

  const removeIngredient = (id: string) => {
    markEdited('ingredients');
    setDraft((prev) => ({
      ...prev,
      ingredients: prev.ingredients.filter((ing) => ing.id !== id),
    }));
  };

  // Step helpers
  const updateStep = <K extends keyof CookingStep>(
    id: string,
    field: K,
    value: CookingStep[K]
  ) => {
    markEdited('steps');
    setDraft((prev) => ({
      ...prev,
      steps: prev.steps.map((s) => (s.id === id ? { ...s, [field]: value } : s)),
    }));
  };

  const addStep = () => {
    markEdited('steps');
    const nextNum = draft.steps.length + 1;
    setDraft((prev) => ({
      ...prev,
      steps: [
        ...prev.steps,
        {
          id: `step-${Date.now()}`,
          stepNumber: nextNum,
          title: `Step ${nextNum}`,
          instruction: '',
          originalExpression: '',
          technique: '',
          sensoryCue: '',
          durationHint: '',
          confirmationStatus: 'needs_confirmation',
        },
      ],
    }));
  };

  const removeStep = (id: string) => {
    markEdited('steps');
    setDraft((prev) => ({
      ...prev,
      steps: prev.steps
        .filter((s) => s.id !== id)
        .map((s, idx) => ({ ...s, stepNumber: idx + 1 })),
    }));
  };

  const moveStep = (index: number, direction: -1 | 1) => {
    markEdited('steps');
    setDraft((prev) => {
      const targetIndex = index + direction;
      if (targetIndex < 0 || targetIndex >= prev.steps.length) return prev;
      const copy = [...prev.steps];
      const [moved] = copy.splice(index, 1);
      copy.splice(targetIndex, 0, moved);
      return {
        ...prev,
        steps: copy.map((s, idx) => ({ ...s, stepNumber: idx + 1 })),
      };
    });
  };

  const handleSaveDraftClick = () => {
    if (!draft.title.trim()) {
      setValidationError('Please keep a recipe title before saving.');
      return;
    }
    setValidationError('');
    const next: RecipeRecord = { ...draft, status: 'draft' };
    setDraft(next);
    onSaveDraft(next);
    showFeedback('Saved as draft. You can return to finish reviewing anytime.');
  };

  const openVerifyModal = () => {
    if (!draft.title.trim()) {
      setValidationError('Recipe title is required before verification.');
      return;
    }
    setValidationError('');
    setConfirmChecked(false);
    setConfirmModalOpen(true);
  };

  const confirmVerification = () => {
    if (!confirmChecked) return;
    const verified: RecipeRecord = {
      ...draft,
      status: 'verified',
      verifiedAt: new Date().toISOString().slice(0, 10),
    };
    setConfirmModalOpen(false);
    onVerifyAndSave(verified);
  };

  return (
    <main className="flex-1">
      <div className="max-w-[1280px] mx-auto w-full px-page-margin lg:px-gutter-2xl pt-gutter-md"><GeneratedRecipeNotices recipe={draft} /></div>
      {/* Top Bar */}
      <section className="bg-soft-white border-b border-outline py-section-sm">
        <div className="max-w-[1280px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-md">
          <div className="flex flex-wrap items-center justify-between gap-gutter-md">
            <button
              type="button"
              onClick={onBackToRecipes}
              className="inline-flex items-center gap-1.5 font-label text-label-md text-muted-charcoal hover:text-forest-green transition-colors cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                arrow_back
              </span>
              <span>Back to Collection</span>
            </button>

            <div className="flex flex-wrap items-center gap-gutter-sm">
              <button
                type="button"
                onClick={handleSaveDraftClick}
                className="px-gutter-lg py-2.5 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
              >
                Save as Draft
              </button>
              <button
                type="button"
                onClick={openVerifyModal}
                className="px-gutter-lg py-2.5 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover transition-colors whitespace-nowrap cursor-pointer"
              >
                Verify and Save Recipe
              </button>
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <span className="font-label text-label-sm uppercase text-sage-text">
              03 · Review and Preserve · {draft.recordingLanguage}
              {draft.otherLanguageDetail ? ` (${draft.otherLanguageDetail})` : ''}
            </span>
            <h1 className="font-display text-display-lg-mobile lg:text-headline-lg text-charcoal">
              Review &amp; edit your family recipe
            </h1>
            <p className="font-body text-body-sm text-muted-charcoal max-w-2xl">
              Original expressions stay preserved verbatim. Leave unspecified quantities as
              &ldquo;Not specified&rdquo; unless a family member confirms them.
            </p>
          </div>

          {/* Mobile Tab Switcher */}
          <div
            role="tablist"
            aria-label="Review layout tabs"
            className="lg:hidden grid grid-cols-2 gap-1 p-1 rounded-sm bg-stone-grey border border-outline-strong"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mobileTab === 'memory'}
              onClick={() => setMobileTab('memory')}
              className={`py-2 rounded-xs font-label text-label-sm transition-colors cursor-pointer ${
                mobileTab === 'memory'
                  ? 'bg-forest-green text-on-forest'
                  : 'text-charcoal hover:bg-soft-white'
              }`}
            >
              Original Family Memory
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mobileTab === 'structured'}
              onClick={() => setMobileTab('structured')}
              className={`py-2 rounded-xs font-label text-label-sm transition-colors cursor-pointer ${
                mobileTab === 'structured'
                  ? 'bg-forest-green text-on-forest'
                  : 'text-charcoal hover:bg-soft-white'
              }`}
            >
              Structured Recipe
            </button>
          </div>

          {feedback && (
            <div className="rounded-sm border border-muted-sage bg-stone-grey/50 px-gutter-md py-gutter-sm font-body text-body-sm text-sage-text">
              {feedback}
            </div>
          )}

          {validationError && (
            <div
              role="alert"
              className="rounded-sm border border-burnt-copper bg-burnt-copper/10 px-gutter-md py-gutter-sm font-body text-body-sm text-burnt-copper-hover"
            >
              {validationError}
            </div>
          )}
        </div>
      </section>

      {/* Two-Column Review Workspace */}
      <section className="bg-stone-grey py-section-sm lg:py-section-md">
        <div className="max-w-[1280px] mx-auto px-page-margin lg:px-gutter-2xl grid grid-cols-1 lg:grid-cols-12 gap-gutter-xl items-start">
          {/* LEFT: Original Family Memory */}
          <aside
            className={`lg:col-span-5 lg:sticky lg:top-24 flex flex-col gap-gutter-lg ${
              mobileTab === 'memory' ? 'flex' : 'hidden lg:flex'
            }`}
          >
            <div className="bg-forest-green border border-forest-green-border rounded-lg p-gutter-xl text-on-forest flex flex-col gap-gutter-lg">
              <div className="flex flex-col gap-1 pb-gutter-md border-b border-forest-green-border">
                <span className="font-label text-label-sm uppercase text-copper-highlight">
                  Original Family Memory
                </span>
                <h2 className="font-headline text-headline-sm text-on-forest">
                  {draft.recordingLanguage}
                  {draft.otherLanguageDetail ? ` (${draft.otherLanguageDetail})` : ''}
                </h2>
              </div>

              {/* Audio Playback */}
              {audioAssets.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <span className="font-label text-label-sm uppercase text-on-forest-muted">
                    Audio Recording
                  </span>
                  {audioAssets.map((asset) => (
                    <div key={asset.id} className="flex flex-col gap-1">
                      <span className="font-body text-body-sm text-on-forest-muted">
                        {asset.name}
                      </span>
                      <audio controls src={asset.previewUrl} className="w-full" />
                    </div>
                  ))}
                </div>
              )}

              {/* Video Playback */}
              {videoAssets.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <span className="font-label text-label-sm uppercase text-on-forest-muted">
                    Cooking Video
                  </span>
                  {videoAssets.map((asset) => (
                    <div key={asset.id} className="flex flex-col gap-1">
                      <span className="font-body text-body-sm text-on-forest-muted">
                        {asset.name}
                      </span>
                      <video
                        controls
                        src={asset.previewUrl}
                        className="w-full max-h-64 rounded-sm bg-charcoal"
                      />
                    </div>
                  ))}
                </div>
              )}

              {/* Uploaded Photographs */}
              {photoAssets.length > 0 && (
                <div className="flex flex-col gap-gutter-sm">
                  <span className="font-label text-label-sm uppercase text-on-forest-muted">
                    Photographs
                  </span>
                  <div className="grid grid-cols-2 gap-gutter-sm">
                    {photoAssets.map((asset) => (
                      <button
                        key={asset.id}
                        type="button"
                        onClick={() => setLightboxUrl(asset.previewUrl)}
                        className="overflow-hidden rounded-sm border border-forest-green-border cursor-pointer"
                      >
                        <img
                          src={asset.previewUrl}
                          alt={asset.name}
                          className="w-full aspect-square object-cover"
                        />
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Media metadata whose temporary blob preview expired after refresh */}
              {draft.mediaAssets.some((a) => !a.previewUrl) && (
                <div className="rounded-sm border border-forest-green-border bg-forest-green-hover p-gutter-md flex flex-col gap-1.5">
                  <span className="font-label text-label-sm uppercase text-copper-highlight">
                    Local Media Not Persisted
                  </span>
                  <p className="font-body text-body-sm text-on-forest-muted">
                    Browser refresh clears temporary audio, video, and photo previews. Permanent
                    media storage will activate once connected to the backend:
                  </p>
                  <ul className="font-body text-body-sm text-on-forest list-disc pl-5">
                    {draft.mediaAssets
                      .filter((a) => !a.previewUrl)
                      .map((a) => (
                        <li key={a.id} className="truncate">
                          {a.name} ({a.type})
                        </li>
                      ))}
                  </ul>
                </div>
              )}

              {/* Original Transcript / Quotes */}
              <div className="flex flex-col gap-gutter-md">
                <span className="font-label text-label-sm uppercase text-on-forest-muted">
                  Original Transcript &amp; Expressions
                </span>
                {draft.originalConversation.length > 0 ? (
                  draft.originalConversation.map((q) => (
                    <div
                      key={q.id}
                      className="pt-gutter-sm first:pt-0 border-t first:border-t-0 border-forest-green-border flex flex-col gap-1"
                    >
                      {q.timestamp && (
                        <span className="font-label text-label-sm text-copper-highlight tabular-nums">
                          {q.timestamp}
                        </span>
                      )}
                      <p className="font-quote italic text-body-md text-on-forest">
                        &ldquo;{q.quote}&rdquo;
                      </p>
                      {q.translation && (
                        <p className="font-body text-body-sm text-on-forest-muted">
                          {q.translation}
                        </p>
                      )}
                    </div>
                  ))
                ) : draft.rawNotes ? (
                  <p className="font-body text-body-sm text-on-forest-muted whitespace-pre-wrap">
                    {draft.rawNotes}
                  </p>
                ) : (
                  <p className="font-body text-body-sm text-on-forest-muted">
                    No transcript attached yet. Transcribed lines from audio or video will appear
                    here once processed by the backend.
                  </p>
                )}
              </div>
            </div>
          </aside>

          {/* RIGHT: Your Recipe — Structured */}
          <div
            className={`lg:col-span-7 flex flex-col gap-gutter-xl ${
              mobileTab === 'structured' ? 'flex' : 'hidden lg:flex'
            }`}
          >
            {/* Recipe Information Card */}
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-md">
              <div className="pb-gutter-sm border-b border-outline">
                <span className="font-label text-label-sm uppercase text-sage-text">
                  Your Recipe — Structured
                </span>
                <h2 className="font-headline text-headline-sm text-charcoal">Recipe information</h2>
              </div>

              <label className="flex flex-col gap-1.5">
                <span className="font-label text-label-sm text-charcoal">Recipe title</span>
                <input
                  type="text"
                  value={draft.title}
                  onChange={(e) => { markEdited('title'); setDraft({ ...draft, title: e.target.value }); }}
                  className="px-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-headline text-headline-sm text-charcoal focus:outline-none focus:border-forest-green"
                />
              </label>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md">
                <label className="flex flex-col gap-1.5">
                  <span className="font-label text-label-sm text-charcoal">
                    Who taught you this
                  </span>
                  <input
                    type="text"
                    value={draft.familyMember}
                    onChange={(e) => { markEdited('familyMember'); setDraft({ ...draft, familyMember: e.target.value }); }}
                    placeholder="Optional"
                    className="px-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                  />
                </label>

                <label className="flex flex-col gap-1.5">
                  <span className="font-label text-label-sm text-charcoal">Category</span>
                  <select
                    value={draft.category}
                    onChange={(e) =>
                      { markEdited('category'); setDraft({ ...draft, category: e.target.value as RecipeCategory }); }
                    }
                    className="px-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                  >
                    {CATEGORIES.map((cat) => (
                      <option key={cat} value={cat}>
                        {cat}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="flex flex-col gap-1.5">
                <span className="font-label text-label-sm text-charcoal">Family story</span>
                <textarea
                  rows={3}
                  value={draft.familyStory}
                  onChange={(e) => { markEdited('familyStory'); setDraft({ ...draft, familyStory: e.target.value }); }}
                  placeholder="Optional story or context behind this recipe."
                  className="px-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                />
              </label>
            </div>

            {/* Ingredients Card */}
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm pb-gutter-md border-b border-outline">
                <div>
                  <span className="font-label text-label-sm uppercase text-sage-text">
                    Ingredients
                  </span>
                  <h2 className="font-headline text-headline-sm text-charcoal">
                    Quantities &amp; original expressions
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={addIngredient}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-strong text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                    add
                  </span>
                  <span>Add Ingredient</span>
                </button>
              </div>

              {draft.ingredients.length === 0 ? (
                <p className="font-body text-body-sm text-muted-charcoal">
                  No ingredients recorded yet. Click &ldquo;Add Ingredient&rdquo; to enter them
                  manually while reviewing your family memory.
                </p>
              ) : (
                <div className="flex flex-col gap-gutter-md">
                  {draft.ingredients.map((ing) => (
                    <div
                      key={ing.id}
                      className={`rounded-md border p-gutter-md flex flex-col gap-gutter-sm ${
                        ing.confirmationStatus === 'needs_confirmation'
                          ? 'border-burnt-copper/60 bg-burnt-copper/5'
                          : 'border-outline bg-stone-grey/25'
                      }`}
                    >
                      <div className="grid grid-cols-1 sm:grid-cols-12 gap-gutter-sm">
                        <input
                          type="text"
                          value={ing.name}
                          onChange={(e) => updateIngredient(ing.id, 'name', e.target.value)}
                          placeholder="Ingredient name"
                          aria-label="Ingredient name"
                          className="sm:col-span-4 px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <input
                          type="text"
                          value={ing.quantity}
                          onChange={(e) => updateIngredient(ing.id, 'quantity', e.target.value)}
                          placeholder="Not specified"
                          aria-label="Ingredient quantity"
                          className="sm:col-span-3 px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <input
                          type="text"
                          value={ing.unit || ''}
                          onChange={(e) => updateIngredient(ing.id, 'unit', e.target.value)}
                          placeholder="Unit"
                          aria-label="Ingredient unit"
                          className="sm:col-span-2 px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <select
                          value={ing.confirmationStatus}
                          onChange={(e) =>
                            updateIngredient(
                              ing.id,
                              'confirmationStatus',
                              e.target.value as ConfirmationStatus
                            )
                          }
                          aria-label="Confirmation status"
                          className={`sm:col-span-3 px-2 py-1.5 rounded-xs bg-soft-white border border-outline-strong font-label text-label-sm focus:outline-none focus:border-forest-green ${CONFIRMATION_COLORS[ing.confirmationStatus]}`}
                        >
                          {Object.entries(CONFIRMATION_LABELS).map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                        <input
                          type="text"
                          value={ing.originalExpression}
                          onChange={(e) =>
                            updateIngredient(ing.id, 'originalExpression', e.target.value)
                          }
                          placeholder='Original expression (e.g., "konchem ghee")'
                          aria-label="Original spoken expression"
                          className="flex-1 min-w-[200px] px-2.5 py-1 rounded-xs bg-transparent border-b border-outline font-body text-body-sm italic text-muted-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <div className="flex items-center gap-gutter-sm">
                          {ing.confirmationStatus !== 'confirmed' && (
                            <button
                              type="button"
                              onClick={() =>
                                updateIngredient(ing.id, 'confirmationStatus', 'confirmed')
                              }
                              className="font-label text-label-sm text-sage-text hover:underline cursor-pointer"
                            >
                              Mark Confirmed
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => removeIngredient(ing.id)}
                            aria-label={`Remove ${ing.name || 'ingredient'}`}
                            className="text-muted-charcoal hover:text-burnt-copper-hover cursor-pointer"
                          >
                            <span
                              className="material-symbols-outlined text-[18px]"
                              aria-hidden="true"
                            >
                              delete_outline
                            </span>
                          </button>
                        </div>
                      </div>
                      {ing.confidence && <span className="font-body text-body-sm text-muted-charcoal">Backend confidence: {ing.confidence} · Review against source</span>}
                      <EvidenceReferences evidenceIds={ing.evidenceIds} evidence={draft.evidence || []} mediaNames={mediaNames} />
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Cooking Steps Card */}
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm pb-gutter-md border-b border-outline">
                <div>
                  <span className="font-label text-label-sm uppercase text-sage-text">Method</span>
                  <h2 className="font-headline text-headline-sm text-charcoal">
                    Cooking steps &amp; sensory cues
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={addStep}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-sm border border-outline-strong text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
                >
                  <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                    add
                  </span>
                  <span>Add Step</span>
                </button>
              </div>

              {draft.steps.length === 0 ? (
                <p className="font-body text-body-sm text-muted-charcoal">
                  No cooking steps added yet. Click &ldquo;Add Step&rdquo; to document the cooking
                  sequence.
                </p>
              ) : (
                <ol className="flex flex-col gap-gutter-md">
                  {draft.steps.map((step, index) => (
                    <li
                      key={step.id}
                      className="rounded-md border border-outline bg-stone-grey/25 p-gutter-md flex flex-col gap-gutter-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                        <span className="font-label text-label-sm uppercase text-sage-text tabular-nums">
                          Step 0{step.stepNumber}
                          {step.timestamp ? ` · Source ${step.timestamp}` : ''}
                        </span>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={index === 0}
                            onClick={() => moveStep(index, -1)}
                            aria-label={`Move step ${step.stepNumber} up`}
                            className="w-7 h-7 rounded-xs border border-outline flex items-center justify-center text-charcoal hover:bg-stone-grey disabled:opacity-35 cursor-pointer"
                          >
                            <span
                              className="material-symbols-outlined text-[16px]"
                              aria-hidden="true"
                            >
                              arrow_upward
                            </span>
                          </button>
                          <button
                            type="button"
                            disabled={index === draft.steps.length - 1}
                            onClick={() => moveStep(index, 1)}
                            aria-label={`Move step ${step.stepNumber} down`}
                            className="w-7 h-7 rounded-xs border border-outline flex items-center justify-center text-charcoal hover:bg-stone-grey disabled:opacity-35 cursor-pointer"
                          >
                            <span
                              className="material-symbols-outlined text-[16px]"
                              aria-hidden="true"
                            >
                              arrow_downward
                            </span>
                          </button>
                          <button
                            type="button"
                            onClick={() => removeStep(step.id)}
                            aria-label={`Remove step ${step.stepNumber}`}
                            className="w-7 h-7 rounded-xs flex items-center justify-center text-muted-charcoal hover:text-burnt-copper-hover cursor-pointer"
                          >
                            <span
                              className="material-symbols-outlined text-[16px]"
                              aria-hidden="true"
                            >
                              delete_outline
                            </span>
                          </button>
                        </div>
                      </div>

                      <textarea
                        rows={3}
                        value={step.instruction}
                        onChange={(e) => updateStep(step.id, 'instruction', e.target.value)}
                        placeholder="Describe this cooking step clearly..."
                        aria-label={`Instruction for step ${step.stepNumber}`}
                        className="font-body text-body-sm text-charcoal bg-soft-white border border-outline-strong rounded-xs px-2.5 py-2 focus:outline-none focus:border-forest-green"
                      />

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-sm">
                        <input
                          type="text"
                          value={step.originalExpression}
                          onChange={(e) =>
                            updateStep(step.id, 'originalExpression', e.target.value)
                          }
                          placeholder="Original spoken expression"
                          aria-label={`Original expression for step ${step.stepNumber}`}
                          className="px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline font-body text-body-sm italic text-muted-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <input
                          type="text"
                          value={step.sensoryCue}
                          onChange={(e) => updateStep(step.id, 'sensoryCue', e.target.value)}
                          placeholder="Sensory cue (aroma, texture, color)"
                          aria-label={`Sensory cue for step ${step.stepNumber}`}
                          className="px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                        />
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-sm">
                        <input
                          type="text"
                          value={step.durationHint}
                          onChange={(e) => updateStep(step.id, 'durationHint', e.target.value)}
                          placeholder="Time (only if explicitly stated)"
                          aria-label={`Stated time for step ${step.stepNumber}`}
                          className="px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline font-body text-body-sm text-charcoal focus:outline-none focus:border-forest-green"
                        />
                        <select
                          value={step.confirmationStatus}
                          onChange={(e) =>
                            updateStep(
                              step.id,
                              'confirmationStatus',
                              e.target.value as ConfirmationStatus
                            )
                          }
                          aria-label={`Confirmation status for step ${step.stepNumber}`}
                          className={`px-2.5 py-1.5 rounded-xs bg-soft-white border border-outline font-label text-label-sm focus:outline-none focus:border-forest-green ${CONFIRMATION_COLORS[step.confirmationStatus]}`}
                        >
                          {Object.entries(CONFIRMATION_LABELS).map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      {step.confidence && <span className="font-body text-body-sm text-muted-charcoal">Backend confidence: {step.confidence}{step.isEstimated ? ' · Marked estimated by backend' : ''}</span>}
                      <EvidenceReferences evidenceIds={step.evidenceIds} evidence={draft.evidence || []} mediaNames={mediaNames} />
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {/* Bottom Actions */}
            <div className="flex flex-wrap items-center justify-between gap-gutter-md pt-gutter-sm">
              <button
                type="button"
                onClick={() => onDelete(draft.id)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-sm text-muted-charcoal hover:text-burnt-copper-hover font-label text-label-sm transition-colors cursor-pointer"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  delete_outline
                </span>
                <span>Remove Recipe</span>
              </button>

              <div className="flex flex-wrap items-center gap-gutter-sm">
                <button
                  type="button"
                  onClick={handleSaveDraftClick}
                  className="px-gutter-lg py-2.5 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-md hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
                >
                  Save as Draft
                </button>
                <button
                  type="button"
                  onClick={openVerifyModal}
                  className="px-gutter-xl py-2.5 rounded-sm bg-primary text-on-primary font-label text-label-md hover:bg-primary-hover transition-colors whitespace-nowrap cursor-pointer"
                >
                  Verify and Save Recipe
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Verification Confirmation Modal */}
      {confirmModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="verify-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-gutter-md bg-charcoal/60"
          onClick={() => setConfirmModalOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-lg bg-soft-white border border-outline-strong p-gutter-xl shadow-[0_16px_40px_-8px_rgba(40,43,40,0.22)] flex flex-col gap-gutter-md"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex flex-col gap-1 pb-gutter-sm border-b border-outline">
              <span className="font-label text-label-sm uppercase text-sage-text">
                Final Verification
              </span>
              <h2 id="verify-modal-title" className="font-headline text-headline-sm text-charcoal">
                Verify and save this family recipe?
              </h2>
            </div>

            <p className="font-body text-body-sm text-muted-charcoal">
              {needsReviewCount > 0
                ? `${needsReviewCount} item${needsReviewCount === 1 ? ' is' : 's are'} still marked "Needs confirmation". You may still save them honestly as-is or go back to confirm.`
                : 'All reviewed items are ready to preserve in your verified family cookbook.'}
              {notSpecifiedCount > 0
                ? ` ${notSpecifiedCount} ingredient${notSpecifiedCount === 1 ? ' remains' : 's remain'} intentionally marked "Not specified".`
                : ''}
            </p>

            <label className="flex items-start gap-2.5 cursor-pointer pt-1">
              <input
                type="checkbox"
                checked={confirmChecked}
                onChange={(e) => setConfirmChecked(e.target.checked)}
                className="mt-1 rounded-xs border-outline-strong text-forest-green focus:ring-forest-green"
              />
              <span className="font-body text-body-sm text-charcoal">
                I have reviewed the ingredients, original expressions, and cooking instructions.
              </span>
            </label>

            <div className="flex items-center justify-end gap-gutter-sm pt-gutter-sm border-t border-outline">
              <button
                type="button"
                onClick={() => setConfirmModalOpen(false)}
                className="px-gutter-lg py-2 rounded-sm border border-outline-strong text-charcoal font-label text-label-sm hover:bg-stone-grey cursor-pointer"
              >
                Keep Editing
              </button>
              <button
                type="button"
                disabled={!confirmChecked}
                onClick={confirmVerification}
                className="px-gutter-lg py-2 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover disabled:opacity-45 cursor-pointer"
              >
                Confirm &amp; Preserve
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Photo Lightbox */}
      {lightboxUrl && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Photograph preview"
          className="fixed inset-0 z-50 flex items-center justify-center p-gutter-lg bg-charcoal/85"
          onClick={() => setLightboxUrl(null)}
        >
          <img
            src={lightboxUrl}
            alt="Full photograph preview"
            className="max-h-[85vh] max-w-[90vw] rounded-md border border-soft-white/20 object-contain"
          />
        </div>
      )}
    </main>
  );
}
