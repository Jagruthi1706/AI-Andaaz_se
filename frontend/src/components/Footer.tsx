import type { AppView } from '../types/recipe';

interface FooterProps {
  brandName?: string;
  onNavigate: (view: AppView, anchor?: string) => void;
  onOpenPrivacy: () => void;
}

export function Footer({ brandName = 'AI Andaaz Se', onNavigate, onOpenPrivacy }: FooterProps) {
  return (
    <footer className="bg-soft-white border-t border-outline py-gutter-2xl no-print">
      <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-xl">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-gutter-lg">
          <div className="flex flex-col gap-gutter-xs">
            <span className="font-headline text-headline-sm text-forest-green">{brandName}</span>
            <p className="font-body text-body-sm text-muted-charcoal">
              Recipes are instructions. Traditions are stories.
            </p>
          </div>

          <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-gutter-lg">
            <button
              type="button"
              onClick={() => onNavigate('home', 'home')}
              className="font-label text-label-lg text-muted-charcoal hover:text-forest-green transition-colors duration-state-change whitespace-nowrap cursor-pointer"
            >
              Home
            </button>
            <button
              type="button"
              onClick={() => onNavigate('home', 'how-it-works')}
              className="font-label text-label-lg text-muted-charcoal hover:text-forest-green transition-colors duration-state-change whitespace-nowrap cursor-pointer"
            >
              How It Works
            </button>
            <button
              type="button"
              onClick={() => onNavigate('home', 'our-story')}
              className="font-label text-label-lg text-muted-charcoal hover:text-forest-green transition-colors duration-state-change whitespace-nowrap cursor-pointer"
            >
              Our Story
            </button>
            <button
              type="button"
              onClick={() => onNavigate('my-recipes')}
              className="font-label text-label-lg text-muted-charcoal hover:text-forest-green transition-colors duration-state-change whitespace-nowrap cursor-pointer"
            >
              My Recipes
            </button>
            <button
              type="button"
              onClick={onOpenPrivacy}
              className="font-label text-label-lg text-muted-charcoal hover:text-forest-green transition-colors duration-state-change whitespace-nowrap cursor-pointer"
            >
              Privacy
            </button>
          </nav>
        </div>

        <div className="pt-gutter-lg border-t border-outline flex flex-col sm:flex-row sm:items-center justify-between gap-gutter-sm">
          <p className="font-body text-body-sm text-muted-charcoal">
            Made with love for the recipes that bring us together.
          </p>
          <p className="font-label text-label-sm text-muted-charcoal">
            WeMakeDevs Winter Hacks 2026
          </p>
        </div>
      </div>
    </footer>
  );
}
