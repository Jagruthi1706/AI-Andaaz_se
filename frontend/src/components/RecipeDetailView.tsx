import { useMemo, useState } from 'react';
import type { ConfirmationStatus, RecipeRecord } from '../types/recipe';
import { RecipeImage } from './RecipeImage';
import { EvidenceReferences } from './EvidenceReferences';
import { GeneratedRecipeNotices } from './GeneratedRecipeNotices';

interface RecipeDetailViewProps {
  recipe: RecipeRecord;
  onBackToCollection: () => void;
  onEditRecipe: () => void;
  onViewProcessing: () => void;
}

const CONFIRMATION_LABELS: Record<ConfirmationStatus, string> = {
  confirmed: 'Confirmed',
  needs_confirmation: 'Needs confirmation',
  ai_interpretation: 'AI interpretation',
  not_specified: 'Not specified',
};

export function RecipeDetailView({
  recipe,
  onBackToCollection,
  onEditRecipe,
  onViewProcessing,
}: RecipeDetailViewProps) {
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);

  const audioAssets = useMemo(
    () => recipe.mediaAssets.filter((a) => a.type === 'audio' && a.previewUrl),
    [recipe.mediaAssets]
  );
  const videoAssets = useMemo(
    () => recipe.mediaAssets.filter((a) => a.type === 'video' && a.previewUrl),
    [recipe.mediaAssets]
  );
  const photoAssets = useMemo(
    () => recipe.mediaAssets.filter((a) => a.type === 'photos' && a.previewUrl),
    [recipe.mediaAssets]
  );
  const mediaNames = useMemo(() => new Map(recipe.mediaAssets.map((asset) => [asset.registeredAsset?.sample_id || asset.id, asset.name])), [recipe.mediaAssets]);

  const isVerified = recipe.status === 'verified';

  return (
    <main className="flex-1">
      <div className="max-w-[1100px] mx-auto w-full px-page-margin lg:px-gutter-2xl pt-gutter-md"><GeneratedRecipeNotices recipe={recipe} /></div>
      {/* Recipe Header */}
      <section className="bg-soft-white border-b border-outline py-section-sm">
        <div className="max-w-[1100px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-xl">
          <div className="flex flex-wrap items-center justify-between gap-gutter-md no-print">
            <button
              type="button"
              onClick={onBackToCollection}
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
                onClick={() => window.print()}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-outline-strong text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  print
                </span>
                <span>Print Recipe</span>
              </button>
              <button
                type="button"
                onClick={onEditRecipe}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-forest-green text-on-forest font-label text-label-sm hover:bg-forest-green-hover transition-colors whitespace-nowrap cursor-pointer"
              >
                <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                  edit
                </span>
                <span>Edit Recipe</span>
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-12 gap-gutter-xl items-center">
            <div className="md:col-span-5">
              <div className="rounded-lg overflow-hidden border border-outline-strong bg-stone-grey aspect-[4/3]">
                <RecipeImage src={recipe.imageUrl} alt={recipe.imageAlt} />
              </div>
            </div>

            <div className="md:col-span-7 flex flex-col gap-gutter-md">
              <div className="flex flex-wrap items-center gap-gutter-sm font-label text-label-sm">
                <span className="uppercase text-sage-text">{recipe.category}</span>
                <span aria-hidden="true">·</span>
                <span
                  className={`inline-flex items-center gap-1 ${
                    isVerified
                      ? 'text-sage-text'
                      : recipe.status === 'processing'
                        ? 'text-forest-green'
                        : 'text-burnt-copper-hover'
                  }`}
                >
                  <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                    {isVerified
                      ? 'verified'
                      : recipe.status === 'processing'
                        ? 'hourglass_top'
                        : 'edit_note'}
                  </span>
                  <span>
                    {isVerified
                      ? 'Verified'
                      : recipe.status === 'processing'
                        ? 'Processing'
                        : 'Draft — Not yet verified'}
                  </span>
                </span>
                {recipe.isSample && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="text-muted-charcoal">Sample demo</span>
                  </>
                )}
              </div>

              <h1 className="font-display text-display-lg-mobile lg:text-headline-lg text-charcoal text-balance">
                {recipe.title}
              </h1>

              {recipe.familyStory && (
                <p className="font-body text-body-md text-muted-charcoal text-pretty max-w-prose">
                  {recipe.familyStory}
                </p>
              )}

              {recipe.handwrittenNote && (
                <p className="font-handwritten text-handwritten-md text-burnt-copper-hover">
                  &ldquo;{recipe.handwrittenNote}&rdquo;
                </p>
              )}

              <dl className="pt-gutter-md border-t border-outline grid grid-cols-2 sm:grid-cols-3 gap-gutter-md font-body text-body-sm">
                {recipe.familyMember && (
                  <div>
                    <dt className="font-label text-label-sm uppercase text-muted-charcoal">
                      Shared By
                    </dt>
                    <dd className="text-charcoal font-medium">{recipe.familyMember}</dd>
                  </div>
                )}
                <div>
                  <dt className="font-label text-label-sm uppercase text-muted-charcoal">
                    Original Language
                  </dt>
                  <dd className="text-charcoal font-medium">
                    {recipe.recordingLanguage}
                    {recipe.otherLanguageDetail ? ` (${recipe.otherLanguageDetail})` : ''}
                  </dd>
                </div>
                <div>
                  <dt className="font-label text-label-sm uppercase text-muted-charcoal">
                    {isVerified ? 'Date Preserved' : 'Created'}
                  </dt>
                  <dd className="text-charcoal font-medium tabular-nums">
                    {recipe.verifiedAt || recipe.createdAt}
                  </dd>
                </div>
              </dl>

              {!isVerified && (
                <div className="pt-gutter-xs no-print">
                  <button
                    type="button"
                    onClick={recipe.status === 'processing' ? onViewProcessing : onEditRecipe}
                    className="px-gutter-lg py-2 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover transition-colors cursor-pointer"
                  >
                    {recipe.status === 'processing'
                      ? 'Open Processing Timeline'
                      : 'Review & Verify Recipe'}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Main Cookbook Reading Layout */}
      <section className="bg-stone-grey py-section-sm lg:py-section-md">
        <div className="max-w-[1100px] mx-auto px-page-margin lg:px-gutter-2xl grid grid-cols-1 lg:grid-cols-12 gap-gutter-xl items-start">
          {/* Left Column: Ingredients & Original Media */}
          <div className="lg:col-span-5 flex flex-col gap-gutter-xl">
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-md">
              <div className="pb-gutter-sm border-b border-outline">
                <span className="font-label text-label-sm uppercase text-sage-text">
                  Ingredients
                </span>
                <h2 className="font-headline text-headline-sm text-charcoal">What you need</h2>
              </div>

              {recipe.ingredients.length === 0 ? (
                <p className="font-body text-body-sm text-muted-charcoal">
                  No ingredients have been recorded yet.
                </p>
              ) : (
                <ul className="flex flex-col divide-y divide-outline">
                  {recipe.ingredients.map((ing) => (
                    <li key={ing.id} className="py-3 flex flex-col gap-0.5">
                      <div className="flex items-baseline justify-between gap-gutter-sm">
                        <span className="font-body text-body-md text-charcoal font-medium">
                          {ing.name}
                        </span>
                        <span
                          className={`font-label text-label-sm whitespace-nowrap ${
                            ing.confirmationStatus === 'not_specified'
                              ? 'text-muted-charcoal italic'
                              : ing.confirmationStatus === 'needs_confirmation'
                                ? 'text-burnt-copper-hover'
                                : 'text-sage-text'
                          }`}
                        >
                          {[ing.quantity, ing.unit].filter(Boolean).join(' ') || 'Not specified'}
                        </span>
                      </div>
                      {ing.originalExpression && (
                        <span className="font-body text-body-sm italic text-muted-charcoal">
                          &ldquo;{ing.originalExpression}&rdquo; ·{' '}
                          {CONFIRMATION_LABELS[ing.confirmationStatus]}
                        </span>
                      )}
                      {ing.confidence && <span className="font-body text-body-sm text-muted-charcoal">Backend confidence: {ing.confidence} · Review against source</span>}
                      <EvidenceReferences evidenceIds={ing.evidenceIds} evidence={recipe.evidence || []} mediaNames={mediaNames} />
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* Original Media Panel */}
            {recipe.mediaAssets.length > 0 && (
              <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-md">
                <div className="pb-gutter-sm border-b border-outline">
                  <span className="font-label text-label-sm uppercase text-sage-text">
                    Original Media
                  </span>
                  <h2 className="font-headline text-headline-sm text-charcoal">
                    Captured family memories
                  </h2>
                </div>

                {audioAssets.map((asset) => (
                  <div key={asset.id} className="flex flex-col gap-1">
                    <span className="font-label text-label-sm text-charcoal">{asset.name}</span>
                    <audio controls src={asset.previewUrl} className="w-full" />
                  </div>
                ))}

                {videoAssets.map((asset) => (
                  <div key={asset.id} className="flex flex-col gap-1">
                    <span className="font-label text-label-sm text-charcoal">{asset.name}</span>
                    <video
                      controls
                      src={asset.previewUrl}
                      className="w-full max-h-60 rounded-sm bg-charcoal"
                    />
                  </div>
                ))}

                {photoAssets.length > 0 && (
                  <div className="grid grid-cols-2 gap-gutter-sm">
                    {photoAssets.map((asset) => (
                      <button
                        key={asset.id}
                        type="button"
                        onClick={() => setLightboxUrl(asset.previewUrl)}
                        className="overflow-hidden rounded-sm border border-outline-strong cursor-pointer"
                      >
                        <img
                          src={asset.previewUrl}
                          alt={asset.name}
                          className="w-full aspect-square object-cover"
                        />
                      </button>
                    ))}
                  </div>
                )}
                {recipe.mediaAssets.some((a) => !a.previewUrl) && (
                  <p className="font-body text-body-sm text-muted-charcoal italic">
                    Note: Temporary browser previews for{' '}
                    {recipe.mediaAssets
                      .filter((a) => !a.previewUrl)
                      .map((a) => a.name)
                      .join(', ')}{' '}
                    are not retained after a page refresh. The registered S3 objects are private, and the backend does not provide media preview URLs.
                  </p>
                )}
              </div>
            )}
          </div>

          {/* Right Column: Instructions, Quotes & Provenance */}
          <div className="lg:col-span-7 flex flex-col gap-gutter-xl">
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
              <div className="pb-gutter-sm border-b border-outline">
                <span className="font-label text-label-sm uppercase text-sage-text">Method</span>
                <h2 className="font-headline text-headline-sm text-charcoal">
                  Cooking instructions
                </h2>
              </div>

              {recipe.steps.length === 0 ? (
                <p className="font-body text-body-sm text-muted-charcoal">
                  No cooking instructions have been added yet.
                </p>
              ) : (
                <ol className="flex flex-col gap-gutter-lg">
                  {recipe.steps.map((step) => (
                    <li
                      key={step.id}
                      className="pb-gutter-lg last:pb-0 border-b last:border-b-0 border-outline flex flex-col gap-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-gutter-xs">
                        <span className="font-label text-label-sm uppercase text-forest-green tabular-nums">
                          Step 0{step.stepNumber}
                          {step.durationHint ? ` · ${step.durationHint}` : ''}
                        </span>
                        {step.timestamp && (
                          <span className="font-label text-label-sm text-muted-charcoal tabular-nums">
                            Source {step.timestamp}
                          </span>
                        )}
                      </div>
                      {step.title && (
                        <h3 className="font-headline text-headline-sm text-charcoal">
                          {step.title}
                        </h3>
                      )}
                      <p className="font-body text-body-md text-charcoal text-pretty">
                        {step.instruction}
                      </p>
                      {step.originalExpression && (
                        <p className="font-quote italic text-body-sm text-muted-charcoal">
                          &ldquo;{step.originalExpression}&rdquo;
                        </p>
                      )}
                      {step.sensoryCue && (
                        <p className="font-body text-body-sm text-sage-text">
                          Sensory cue: {step.sensoryCue}
                        </p>
                      )}
                      {step.confidence && <span className="font-body text-body-sm text-muted-charcoal">Backend confidence: {step.confidence}{step.isEstimated ? ' · Marked estimated by backend' : ''}</span>}
                      <EvidenceReferences evidenceIds={step.evidenceIds} evidence={recipe.evidence || []} mediaNames={mediaNames} />
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {/* Original Conversation Quotes */}
            {recipe.originalConversation.length > 0 && (
              <div className="bg-forest-green border border-forest-green-border rounded-lg p-gutter-xl text-on-forest flex flex-col gap-gutter-md">
                <h2 className="font-headline text-headline-sm text-on-forest">
                  Original spoken expressions
                </h2>
                <div className="flex flex-col gap-gutter-md">
                  {recipe.originalConversation.map((q) => (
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
                  ))}
                </div>
              </div>
            )}

            {/* Provenance & Verification Footer Card */}
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl flex flex-col gap-gutter-sm">
              <span className="font-label text-label-sm uppercase text-sage-text">
                Provenance &amp; Verification
              </span>
              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-md font-body text-body-sm">
                <div>
                  <dt className="text-muted-charcoal">Source media types</dt>
                  <dd className="text-charcoal font-medium capitalize">
                    {recipe.submittedMedia.length > 0
                      ? recipe.submittedMedia.join(', ')
                      : 'Written notes'}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-charcoal">Verification status</dt>
                  <dd className="text-charcoal font-medium">
                    {isVerified
                      ? `Verified on ${recipe.verifiedAt || recipe.createdAt}`
                      : recipe.status === 'processing'
                        ? 'Processing — not yet verified'
                        : 'Draft — awaiting verification'}
                  </dd>
                </div>
              </dl>
              {recipe.isSample && (
                <p className="pt-gutter-xs font-body text-body-sm text-muted-charcoal italic">
                  This is a sample demonstration recipe included to showcase the cookbook layout.
                </p>
              )}
            </div>
          </div>
        </div>
      </section>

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
