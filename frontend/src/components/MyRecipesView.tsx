import { useMemo, useState } from 'react';
import type { RecipeCategory, RecipeRecord, RecipeStatus } from '../types/recipe';
import { RecipeImage } from './RecipeImage';

interface MyRecipesViewProps {
  recipes: RecipeRecord[];
  notice?: string;
  onDismissNotice?: () => void;
  onOpenRecipeDetail: (recipeId: string) => void;
  onOpenRecipeReview: (recipeId: string) => void;
  onViewProcessing: (recipeId: string) => void;
  onPreserveNew: () => void;
}

type StatusFilter = 'all' | RecipeStatus;

const STATUS_FILTERS: Array<{ id: StatusFilter; label: string }> = [
  { id: 'all', label: 'All Recipes' },
  { id: 'verified', label: 'Verified' },
  { id: 'draft', label: 'Drafts' },
  { id: 'processing', label: 'Processing' },
];

const CATEGORIES: Array<'All' | RecipeCategory> = [
  'All',
  'Breakfast',
  'Mains',
  'Sweets',
  'Beverages',
  'Seasonal',
  'Sides',
];

function getStatusMeta(status: RecipeStatus): { label: string; className: string; icon: string } {
  switch (status) {
    case 'verified':
      return {
        label: 'Verified',
        className: 'text-sage-text',
        icon: 'verified',
      };
    case 'processing':
      return {
        label: 'Processing',
        className: 'text-forest-green',
        icon: 'hourglass_top',
      };
    default:
      return {
        label: 'Draft',
        className: 'text-burnt-copper-hover',
        icon: 'edit_note',
      };
  }
}

export function MyRecipesView({
  recipes,
  notice,
  onDismissNotice,
  onOpenRecipeDetail,
  onOpenRecipeReview,
  onViewProcessing,
  onPreserveNew,
}: MyRecipesViewProps) {
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [selectedCategory, setSelectedCategory] = useState<'All' | RecipeCategory>('All');
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return recipes.filter((r) => {
      const statusMatch = statusFilter === 'all' || r.status === statusFilter;
      const catMatch = selectedCategory === 'All' || r.category === selectedCategory;
      const qMatch =
        !q ||
        r.title.toLowerCase().includes(q) ||
        r.familyMember.toLowerCase().includes(q) ||
        r.familyStory.toLowerCase().includes(q) ||
        r.region.toLowerCase().includes(q) ||
        r.category.toLowerCase().includes(q);
      return statusMatch && catMatch && qMatch;
    });
  }, [recipes, statusFilter, selectedCategory, query]);

  const counts = useMemo(
    () => ({
      all: recipes.length,
      verified: recipes.filter((r) => r.status === 'verified').length,
      draft: recipes.filter((r) => r.status === 'draft').length,
      processing: recipes.filter((r) => r.status === 'processing').length,
    }),
    [recipes]
  );

  const handleCardPrimaryAction = (recipe: RecipeRecord) => {
    if (recipe.status === 'verified') {
      onOpenRecipeDetail(recipe.id);
    } else if (recipe.status === 'processing') {
      onViewProcessing(recipe.id);
    } else {
      onOpenRecipeReview(recipe.id);
    }
  };

  return (
    <main className="flex-1">
      {/* Intro Band */}
      <section className="bg-soft-white border-b border-outline py-section-sm">
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-lg">
          <div className="flex flex-col md:flex-row md:items-end justify-between gap-gutter-lg">
            <div className="flex flex-col gap-gutter-sm max-w-2xl">
              <div className="flex items-center gap-gutter-sm">
                <span className="w-8 h-px bg-muted-sage shrink-0" aria-hidden="true" />
                <span className="font-label text-label-sm uppercase text-sage-text">
                  AI Andaaz Se Archive
                </span>
              </div>
              <h1 className="font-display text-display-lg-mobile lg:text-headline-lg text-charcoal text-balance">
                Your Family Recipe Collection.
              </h1>
              <p className="font-body text-body-md text-muted-charcoal text-pretty">
                Every recipe holds a memory. Keep yours close.
              </p>
            </div>

            <button
              type="button"
              onClick={onPreserveNew}
              className="w-full sm:w-auto inline-flex items-center justify-center gap-2 px-gutter-xl py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg hover:bg-primary-hover transition-colors whitespace-nowrap shrink-0 cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                add
              </span>
              <span>Preserve Recipe</span>
            </button>
          </div>

          {/* Status Filters, Category Select & Search */}
          <div className="pt-gutter-md border-t border-outline flex flex-col lg:flex-row lg:items-center justify-between gap-gutter-md">
            <div
              role="group"
              aria-label="Filter recipes by status"
              className="inline-flex flex-wrap items-center gap-1 p-1 rounded-sm bg-stone-grey border border-outline-strong"
            >
              {STATUS_FILTERS.map((opt) => {
                const active = statusFilter === opt.id;
                const count = counts[opt.id];
                return (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setStatusFilter(opt.id)}
                    aria-pressed={active}
                    className={`px-3 py-1.5 rounded-xs font-label text-label-sm whitespace-nowrap transition-colors cursor-pointer tabular-nums ${
                      active
                        ? 'bg-forest-green text-on-forest'
                        : 'text-charcoal hover:bg-soft-white'
                    }`}
                  >
                    {opt.label} ({count})
                  </button>
                );
              })}
            </div>

            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-gutter-sm">
              <select
                value={selectedCategory}
                onChange={(e) => setSelectedCategory(e.target.value as 'All' | RecipeCategory)}
                aria-label="Filter by category"
                className="px-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-label text-label-sm text-charcoal focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
              >
                {CATEGORIES.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat === 'All' ? 'All Categories' : cat}
                  </option>
                ))}
              </select>

              <div className="relative w-full sm:w-64">
                <span
                  className="material-symbols-outlined text-[18px] text-muted-charcoal absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
                  aria-hidden="true"
                >
                  search
                </span>
                <input
                  type="search"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search recipes..."
                  aria-label="Search recipes"
                  className="w-full pl-9 pr-3 py-2 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal placeholder:text-muted-charcoal focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                />
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Recipes Grid */}
      <section className="bg-stone-grey py-section-sm lg:py-section-md">
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-lg">
          {notice && (
            <div
              role="status"
              className="rounded-md border border-muted-sage bg-soft-white px-gutter-lg py-gutter-md flex items-start justify-between gap-gutter-md font-body text-body-sm text-charcoal"
            >
              <span>{notice}</span>
              {onDismissNotice && (
                <button
                  type="button"
                  onClick={onDismissNotice}
                  aria-label="Dismiss notice"
                  className="text-muted-charcoal hover:text-charcoal cursor-pointer shrink-0"
                >
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    close
                  </span>
                </button>
              )}
            </div>
          )}
          {filtered.length === 0 ? (
            <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-2xl text-center flex flex-col items-center gap-gutter-md">
              <span
                className="material-symbols-outlined text-[36px] text-muted-sage"
                aria-hidden="true"
              >
                menu_book
              </span>
              <h2 className="font-headline text-headline-sm text-charcoal">
                Your family&apos;s cookbook starts here.
              </h2>
              <p className="font-body text-body-sm text-muted-charcoal max-w-md">
                {recipes.length > 0
                  ? 'No recipes match your current search or filter. Reset filters or preserve a new family memory.'
                  : 'Record a voice note, upload a cooking video, or add handwritten photos to begin.'}
              </p>
              <div className="flex flex-wrap items-center justify-center gap-gutter-sm">
                {(statusFilter !== 'all' || selectedCategory !== 'All' || query.trim()) && (
                  <button
                    type="button"
                    onClick={() => {
                      setStatusFilter('all');
                      setSelectedCategory('All');
                      setQuery('');
                    }}
                    className="px-gutter-lg py-2.5 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors cursor-pointer"
                  >
                    Reset Filters
                  </button>
                )}
                <button
                  type="button"
                  onClick={onPreserveNew}
                  className="px-gutter-lg py-2.5 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover transition-colors cursor-pointer"
                >
                  Preserve Recipe
                </button>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-gutter-lg items-stretch">
              {filtered.map((recipe) => {
                const statusMeta = getStatusMeta(recipe.status);
                const description =
                  recipe.familyStory ||
                  recipe.handwrittenNote ||
                  'Preserved family recipe memory.';

                return (
                  <article
                    key={recipe.id}
                    className="bg-soft-white border border-outline-strong rounded-lg overflow-hidden shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col"
                  >
                    <button
                      type="button"
                      onClick={() => handleCardPrimaryAction(recipe)}
                      className="block w-full aspect-[4/3] overflow-hidden bg-stone-grey text-left cursor-pointer group"
                    >
                      <RecipeImage
                        src={recipe.imageUrl}
                        alt={recipe.imageAlt}
                        className="w-full h-full object-cover transition-transform duration-surface-enter ease-surface-enter group-hover:scale-[1.03]"
                      />
                    </button>

                    <div className="p-gutter-lg flex-1 flex flex-col gap-gutter-sm">
                      <div className="flex flex-wrap items-center justify-between gap-gutter-xs font-label text-label-sm">
                        <span className="text-muted-charcoal">{recipe.category}</span>
                        <span className={`inline-flex items-center gap-1 ${statusMeta.className}`}>
                          <span
                            className="material-symbols-outlined text-[15px]"
                            aria-hidden="true"
                          >
                            {statusMeta.icon}
                          </span>
                          <span>{statusMeta.label}</span>
                        </span>
                      </div>

                      <h2 className="font-headline text-headline-sm text-charcoal">
                        {recipe.title}
                      </h2>

                      <p className="font-body text-body-sm text-muted-charcoal">
                        {recipe.familyMember
                          ? `Shared by ${recipe.familyMember}`
                          : recipe.recordingLanguage}
                        {recipe.isSample && (
                          <span className="text-muted-charcoal/80"> · Sample demo</span>
                        )}
                      </p>

                      <p className="font-body text-body-sm text-muted-charcoal line-clamp-2 text-pretty">
                        {description}
                      </p>

                      <div className="mt-auto pt-gutter-md border-t border-outline flex items-center justify-between gap-gutter-sm">
                        <span className="font-label text-label-sm text-muted-charcoal truncate">
                          {recipe.recordingLanguage}
                        </span>

                        <button
                          type="button"
                          onClick={() => handleCardPrimaryAction(recipe)}
                          className={`px-3.5 py-2 rounded-sm font-label text-label-sm transition-colors whitespace-nowrap cursor-pointer ${
                            recipe.status === 'verified'
                              ? 'bg-forest-green text-on-forest hover:bg-forest-green-hover'
                              : recipe.status === 'processing'
                                ? 'border border-outline-strong text-charcoal hover:bg-stone-grey'
                                : 'bg-primary text-on-primary hover:bg-primary-hover'
                          }`}
                        >
                          {recipe.status === 'verified'
                            ? 'View Recipe'
                            : recipe.status === 'processing'
                              ? 'View Progress'
                              : 'Resume Draft'}
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}

          {/* Honest demonstration notice */}
          {recipes.some((r) => r.isSample) && (
            <p className="mt-gutter-xl text-center font-body text-body-sm text-muted-charcoal">
              Entries marked &ldquo;Sample demo&rdquo; are example recipes for previewing the
              cookbook layout and are not real user submissions.
            </p>
          )}
        </div>
      </section>
    </main>
  );
}
