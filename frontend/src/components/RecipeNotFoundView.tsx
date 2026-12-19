interface RecipeNotFoundViewProps {
  missingId?: string;
  onBackToCollection: () => void;
  onGoHome: () => void;
}

export function RecipeNotFoundView({
  missingId,
  onBackToCollection,
  onGoHome,
}: RecipeNotFoundViewProps) {
  return (
    <main className="flex-1 bg-stone-grey py-section-md">
      <div className="max-w-[680px] mx-auto px-page-margin lg:px-gutter-2xl">
        <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl lg:p-gutter-2xl text-center shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col items-center gap-gutter-lg">
          <span
            className="material-symbols-outlined text-[40px] text-burnt-copper-hover"
            aria-hidden="true"
          >
            menu_book
          </span>

          <div className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-sm uppercase text-sage-text">
              Recipe Unavailable
            </span>
            <h1 className="font-headline text-headline-md text-charcoal">
              We couldn&apos;t find that family recipe.
            </h1>
            <p className="font-body text-body-md text-muted-charcoal max-w-md mx-auto">
              {missingId
                ? `No recipe matches "${missingId}" in this browser's local archive. It may have been removed or created in another session.`
                : 'This recipe link is invalid or no longer available in this browser.'}
            </p>
          </div>

          <div className="flex flex-wrap items-center justify-center gap-gutter-sm pt-gutter-xs">
            <button
              type="button"
              onClick={onBackToCollection}
              className="px-gutter-xl py-3 rounded-sm bg-forest-green text-on-forest font-label text-label-md hover:bg-forest-green-hover transition-colors cursor-pointer"
            >
              Back to Recipe Collection
            </button>
            <button
              type="button"
              onClick={onGoHome}
              className="px-gutter-lg py-3 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-md hover:bg-stone-grey transition-colors cursor-pointer"
            >
              Go Home
            </button>
          </div>
        </div>
      </div>
    </main>
  );
}
