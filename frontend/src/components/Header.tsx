import { useState } from 'react';
import type { AppView } from '../types/recipe';

interface HeaderProps {
  activeView: AppView;
  onNavigate: (view: AppView, anchor?: string) => void;
}

export function Header({ activeView, onNavigate }: HeaderProps) {
  const [mobileOpen, setMobileOpen] = useState(false);

  const handleLinkClick = (view: AppView, anchor?: string) => {
    setMobileOpen(false);
    onNavigate(view, anchor);
  };

  const navLinkClass = (isActive: boolean) =>
    `font-label text-label-lg whitespace-nowrap shrink-0 transition-colors duration-state-change ease-state-change ${
      isActive
        ? 'text-on-forest underline underline-offset-8 decoration-copper-highlight decoration-2'
        : 'text-on-forest-muted hover:text-on-forest'
    }`;

  return (
    <header className="sticky top-0 z-40 bg-forest-green border-b border-forest-green-border no-print">
      <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl h-20 flex items-center justify-between gap-gutter-lg">
        {/* Brand Mark & Name */}
        <button
          type="button"
          onClick={() => handleLinkClick('home', 'home')}
          className="flex items-center gap-gutter-sm group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-copper-highlight rounded-sm whitespace-nowrap shrink-0 cursor-pointer"
        >
          <svg
            className="w-8 h-8 text-on-forest shrink-0"
            viewBox="0 0 32 32"
            fill="none"
            aria-hidden="true"
          >
            <path
              d="M5 7.5C5 6.39543 5.89543 5.5 7 5.5H13.5C14.8807 5.5 16 6.61929 16 8V25.5C16 24.6716 15.3284 24 14.5 24H7C5.89543 24 5 23.1046 5 22V7.5Z"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinejoin="round"
            />
            <path
              d="M27 7.5C27 6.39543 26.1046 5.5 25 5.5H18.5C17.1193 5.5 16 6.61929 16 8V25.5C16 24.6716 16.6716 24 17.5 24H25C26.1046 24 27 23.1046 27 22V7.5Z"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinejoin="round"
            />
            <path
              d="M19.5 11.5C21.2 11.5 22.8 10.6 23.5 9.5C23.5 11.8 22 13.8 19.5 14"
              stroke="#E99777"
              strokeWidth="1.4"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <path
              d="M8.5 11.5H12.5M8.5 15.5H12.5"
              stroke="#DEE4DF"
              strokeWidth="1.4"
              strokeLinecap="round"
            />
          </svg>
          <span className="font-headline text-headline-sm text-on-forest tracking-tight whitespace-nowrap shrink-0">
            AI Andaaz Se
          </span>
        </button>

        {/* Desktop Navigation Links */}
        <nav aria-label="Primary navigation" className="hidden md:flex items-center gap-gutter-xl">
          <button
            type="button"
            onClick={() => handleLinkClick('home', 'home')}
            className={`${navLinkClass(activeView === 'home')} cursor-pointer`}
          >
            Home
          </button>
          <button
            type="button"
            onClick={() => handleLinkClick('home', 'how-it-works')}
            className="font-label text-label-lg text-on-forest-muted hover:text-on-forest transition-colors duration-state-change ease-state-change whitespace-nowrap shrink-0 cursor-pointer"
          >
            How It Works
          </button>
          <button
            type="button"
            onClick={() => handleLinkClick('home', 'our-story')}
            className="font-label text-label-lg text-on-forest-muted hover:text-on-forest transition-colors duration-state-change ease-state-change whitespace-nowrap shrink-0 cursor-pointer"
          >
            Our Story
          </button>
          <button
            type="button"
            onClick={() => handleLinkClick('my-recipes')}
            className={`${navLinkClass(activeView === 'my-recipes' || activeView === 'review')} cursor-pointer`}
          >
            My Recipes
          </button>
        </nav>

        {/* Primary CTA & Mobile Menu Toggle */}
        <div className="flex items-center gap-gutter-sm shrink-0">
          <button
            type="button"
            onClick={() => handleLinkClick('preserve')}
            className="hidden sm:inline-flex items-center justify-center gap-2 px-gutter-lg py-2.5 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-copper-highlight focus-visible:ring-offset-2 focus-visible:ring-offset-forest-green whitespace-nowrap shrink-0 cursor-pointer"
          >
            <span>Preserve a Recipe</span>
          </button>

          <button
            type="button"
            onClick={() => setMobileOpen((prev) => !prev)}
            aria-label="Toggle navigation menu"
            aria-expanded={mobileOpen}
            aria-controls="mobile-nav-drawer"
            className="md:hidden inline-flex items-center justify-center w-10 h-10 rounded-sm border border-soft-white/30 bg-forest-green-hover text-on-forest transition-colors duration-state-change ease-state-change hover:bg-forest-green focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-copper-highlight cursor-pointer"
          >
            <span className="material-symbols-outlined text-[20px]" aria-hidden="true">
              {mobileOpen ? 'close' : 'menu'}
            </span>
          </button>
        </div>
      </div>

      {/* Mobile Navigation Drawer */}
      {mobileOpen && (
        <div
          id="mobile-nav-drawer"
          className="md:hidden border-t border-forest-green-border bg-forest-green px-page-margin py-gutter-lg"
        >
          <nav aria-label="Mobile navigation" className="flex flex-col gap-gutter-md">
            <button
              type="button"
              onClick={() => handleLinkClick('home', 'home')}
              className="text-left font-label text-label-lg text-on-forest-muted hover:text-on-forest py-1 cursor-pointer"
            >
              Home
            </button>
            <button
              type="button"
              onClick={() => handleLinkClick('home', 'how-it-works')}
              className="text-left font-label text-label-lg text-on-forest-muted hover:text-on-forest py-1 cursor-pointer"
            >
              How It Works
            </button>
            <button
              type="button"
              onClick={() => handleLinkClick('home', 'our-story')}
              className="text-left font-label text-label-lg text-on-forest-muted hover:text-on-forest py-1 cursor-pointer"
            >
              Our Story
            </button>
            <button
              type="button"
              onClick={() => handleLinkClick('my-recipes')}
              className="text-left font-label text-label-lg text-on-forest-muted hover:text-on-forest py-1 cursor-pointer"
            >
              My Recipes
            </button>
            <button
              type="button"
              onClick={() => handleLinkClick('preserve')}
              className="mt-2 inline-flex items-center justify-center gap-2 px-gutter-lg py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-primary-hover cursor-pointer"
            >
              <span>Preserve a Recipe</span>
            </button>
          </nav>
        </div>
      )}
    </header>
  );
}
