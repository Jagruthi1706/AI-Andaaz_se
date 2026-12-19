import { HERITAGE_IMAGES } from '../data/seedRecipes';
import type { AppView } from '../types/recipe';
import { RecipeImage } from './RecipeImage';

interface HomeViewProps {
  onNavigate: (view: AppView, anchor?: string) => void;
  onExploreFeaturedRecipe: () => void;
}

const LANDING_IMAGES = {
  hero: 'https://lh3.googleusercontent.com/aida/ALJJyrCQygWqnbLpF4Ii9KVmwSKMT6Pf-MVBIMEVYaKrljEBVe0rlgCdAbZuUz9d90GmzZ7m9wafDB2xOQTCruaiUNx9yFnCnT-mXJxtztpZGKygaBXcFIBurnKpboitxJ_vz10SEptgzdSU6Zg3uTxnqUxaKmudIBxYXaCVuOlkqRFA1Oq0ZoGLHS4fWFbvPM1ATHjQJyHkYWo7IT8mDpc69-HMf7Gk_nROfy7_kFq9jtbXXGo9KH6UFCArOZNvAnbLYc-hWRw',
  step1:
    'https://lh3.googleusercontent.com/aida/ALJJyrBWUvmr1hZe0DU13F4L9Ee51AbpyyEzFVfJvIbUxnXW3ttsvyojDpZUsiVjAL0eBfmQxY8CsWpdWSNzn29jO0nR1DVbgn6rqmNRaFR8oKO6Squ1MBDiQ6jqs0U1xaPebdiolU1nWq82qW1UMz9LhGFbvIUt1pNb51eEuSJZGhxzqVbPeYP0REf9ooVvFwuJ7v2TdvDm10F-94R8kWHYpZJ1rxlbL-XTK7iTdwtueV-82AoPLS0pQoOlPShgY6B5',
  step2:
    'https://lh3.googleusercontent.com/aida/ALJJyrAcI_D4tFUEjCwjeqG4LiKJ63nbpQ9TQtXernzC_yCx-ljCsMl6pPIRt0IPqJUVfAARCCpgECMZI-BhWVxNRVPANGQGhjlbNVPCaYGl39rlehbN_M0ATKWJ9Oa-poKrKd69XzX-dqEgpRRU1wCBXPQSosouS_pn9kFLngS3Hw8s04vMWBSIZWwb0KlcAnq8TCvrrNBOoEyF2G-fPU7O3wIN1WPG90iXSCGkip5W4y4y2evbiJb5ppGr9EZ5SqO38JFeZTsk',
  step3:
    'https://lh3.googleusercontent.com/aida/ALJJyrAJ4Gu35Lty4heQu0s08rN8126k0qWSYVSTB6kD4xSKC7O_qvRWrKnM1iejWCvUd16RyCMUQFAykzL0bu0Y8vsiKGe92NfxFytenrEmDL2VHGynVfqIR8DjEcoWLA68xfsqidmYC8YXV4IbInghcnLSij0XOVlz5TruR-ZXfdQt2dfv8CTrE-TYseTgMp1HRCwUidxvoiEIn350FE0SluVuSDi6wPITnqvz_RqXszAkg_X1uuPv14olnkM-7VVX6l0',
  whyPortrait:
    'https://lh3.googleusercontent.com/aida/ALJJyrA8JKYr866_RXi-snUUdqru3f4jIh4Digvpahv3Z8o0oC9rrvyHcRaK_siGnRkkPy1yhY8gc94Xd9iCv9VXp9aaHKOnerezUJFSQOfpiACJ_GEwKToBtYm0K_zSaHs_6vbrMH6XpAj11NFyofj91KGUJUn686JHN9cAga2nUKX1VRCB3jIwJ9hrNmh5d9AnX60TJt35A-QabC-gh8y1VddVgMS0mNKHEvy89iez14XYZlYYGVeSy9MRmRki',
  featuredHalwa:
    'https://lh3.googleusercontent.com/aida/ALJJyrDem-wkon_jgi8aj9Yu9g_LRI-p53j9hkItFmI8pd0ymLf62nHN0907gjGIDU8EAo4YLKiY6wq6A4TKZTYWIL0JWBTCD8CVWPjvYxGnXj-wAfyOOsiqbOY7EHQmqjuYkc6e4LoJOCCJUK7Mjc24xm_hn9GIet3xJ8eStE5482O8u88wtidrWBOjgidhT0xmnvYfDU_E26cH7wfBYDKrKC_e5GN2FNSVj4nlDCbf2vigZYTsHeEawXgbGuscs2bZQw',
};

const QUOTE_CARDS = [
  {
    quote: '"Add ghee until the kitchen smells right."',
    note: 'Guided by aroma, not a spoon',
  },
  {
    quote: '"Roast until the raw smell disappears."',
    note: 'Patience over a low flame',
  },
  {
    quote: '"Cook until it reaches the right consistency."',
    note: 'What the hands already know',
  },
];

const HOW_IT_WORKS_STEPS = [
  {
    number: '01',
    image: LANDING_IMAGES.step1,
    fallback: HERITAGE_IMAGES.dalMakhani,
    alt: 'Family member recording a grandmother tempering whole spices in a brass pan',
    title: 'Capture the moment',
    description: 'Record your grandmother cooking, upload a video or add photographs.',
  },
  {
    number: '02',
    image: LANDING_IMAGES.step2,
    fallback: HERITAGE_IMAGES.heroKitchen,
    alt: 'Handwritten recipe notebook beside small brass bowls of whole Indian spices',
    title: 'Understand the tradition',
    description:
      'AI helps identify ingredients, cooking steps and sensory instructions from the original conversation.',
  },
  {
    number: '03',
    image: LANDING_IMAGES.step3,
    fallback: HERITAGE_IMAGES.masalaChai,
    alt: 'Cloth-bound heirloom family cookbook open beside a brass cup of masala chai',
    title: 'Preserve it forever',
    description: 'Review, edit and save a beautiful family recipe that future generations can follow.',
  },
];

const WHY_POINTS = [
  {
    number: '01',
    title: 'Preserve the original voice.',
    description: 'Keep the original expressions and language of the person sharing the recipe.',
  },
  {
    number: '02',
    title: 'Never lose the little details.',
    description: 'Capture sensory instructions, cooking techniques and traditional knowledge.',
  },
  {
    number: '03',
    title: 'Respect what is unknown.',
    description: 'Unspecified quantities remain unspecified until someone confirms them.',
  },
  {
    number: '04',
    title: 'Keep memories together.',
    description: 'Preserve photographs, voice recordings and the stories behind every dish.',
  },
];

export function HomeView({ onNavigate, onExploreFeaturedRecipe }: HomeViewProps) {
  const scrollToSection = (sectionId: string) => {
    const el = document.getElementById(sectionId);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <main className="flex-1">
      {/* B. Full-Width Immersive Hero Section */}
      <section
        id="home"
        className="relative min-h-[540px] lg:min-h-[640px] flex items-center overflow-hidden bg-forest-green"
      >
        <div className="absolute inset-0">
          <RecipeImage
            src={LANDING_IMAGES.hero}
            fallbackSrc={HERITAGE_IMAGES.heroKitchen}
            alt="An Indian grandmother smiling warmly while cooking a traditional family dish in a brass kadhai in her sunlit kitchen"
            className="w-full h-full object-cover object-center"
          />
          <div
            className="absolute inset-0 bg-gradient-to-r from-charcoal/85 via-charcoal/65 to-charcoal/35"
            aria-hidden="true"
          />
          <div
            className="absolute inset-0 bg-gradient-to-t from-charcoal/60 via-transparent to-charcoal/25"
            aria-hidden="true"
          />
        </div>

        <div className="relative z-10 w-full max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl py-section-md lg:py-section-lg">
          <div className="max-w-2xl flex flex-col gap-gutter-lg">
            <div className="flex items-center gap-gutter-sm">
              <span className="w-8 h-px bg-copper-highlight shrink-0" aria-hidden="true" />
              <span className="font-label text-label-md uppercase text-on-forest-muted">
                Recipes are instructions. Traditions are stories.
              </span>
            </div>

            <h1 className="font-display text-display-lg-mobile lg:text-display-lg text-on-forest text-balance">
              Every family has a recipe. Every recipe has a story.
            </h1>

            <p className="font-body text-body-lg text-on-forest-muted max-w-prose text-pretty">
              Preserve the flavours, memories and little secrets behind your family&apos;s
              favourite recipes. Record the way your loved ones cook and let AI turn those moments
              into recipes worth passing down.
            </p>

            <div className="flex flex-wrap items-center gap-gutter-md pt-gutter-xs">
              <button
                type="button"
                onClick={() => onNavigate('preserve')}
                className="inline-flex items-center justify-center gap-2 px-gutter-lg py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-copper-highlight focus-visible:ring-offset-2 focus-visible:ring-offset-charcoal whitespace-nowrap cursor-pointer"
              >
                <span>Preserve a Recipe</span>
              </button>

              <button
                type="button"
                onClick={() => scrollToSection('our-story')}
                className="inline-flex items-center justify-center gap-2 px-gutter-lg py-3 rounded-sm bg-soft-white/10 border border-soft-white/55 text-on-forest font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-soft-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-copper-highlight focus-visible:ring-offset-2 focus-visible:ring-offset-charcoal whitespace-nowrap cursor-pointer"
              >
                <span>Discover Our Story</span>
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* C. Emotional Storytelling Section (Deep Forest Green) */}
      <section
        id="our-story"
        className="bg-forest-green border-y border-forest-green-border py-section-sm lg:py-section-lg"
      >
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl">
          <div className="max-w-2xl mx-auto text-center flex flex-col items-center gap-gutter-md mb-gutter-2xl">
            <span className="font-label text-label-sm uppercase text-copper-highlight">
              The Unspoken Craft
            </span>
            <h2 className="font-headline text-headline-lg-mobile lg:text-headline-lg text-on-forest text-balance">
              Some recipes cannot be measured in cups.
            </h2>
            <p className="font-body text-body-lg text-on-forest-muted text-pretty">
              They live in a pinch of this, a little of that, and the wisdom of hands that have made
              them a thousand times.
            </p>
          </div>

          {/* Three Editorial Quote Cards */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-gutter-lg items-stretch">
            {QUOTE_CARDS.map((card) => (
              <article
                key={card.quote}
                className="h-full bg-soft-white text-charcoal border border-forest-green-border rounded-md p-gutter-xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.12)] flex flex-col justify-between gap-gutter-lg"
              >
                <header className="flex flex-col gap-gutter-md">
                  <span className="w-8 h-px bg-burnt-copper" aria-hidden="true" />
                  <h3 className="font-quote italic text-quote-lg text-charcoal text-pretty">
                    {card.quote}
                  </h3>
                </header>
                <div className="pt-gutter-md border-t border-outline">
                  <p className="font-handwritten text-handwritten-md text-burnt-copper-hover">
                    {card.note}
                  </p>
                </div>
              </article>
            ))}
          </div>

          <p className="mt-gutter-xl max-w-2xl mx-auto text-center font-body text-body-md text-on-forest-muted text-pretty">
            Traditional cooking knowledge is passed down through senses, stories, and quiet
            intuition. When we only write down gram weights, we lose the soul of the dish. AI Andaaz
            Se preserves the way your family actually cooks.
          </p>
        </div>
      </section>

      {/* D. How It Works (Stone Grey) */}
      <section id="how-it-works" className="py-section-sm lg:py-section-lg bg-stone-grey">
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl">
          <div className="max-w-2xl flex flex-col gap-gutter-sm mb-gutter-2xl">
            <span className="font-label text-label-sm uppercase text-sage-text">How It Works</span>
            <h2 className="font-headline text-headline-lg-mobile lg:text-headline-lg text-charcoal text-balance">
              From cherished memories to recipes that last.
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-gutter-xl items-stretch">
            {HOW_IT_WORKS_STEPS.map((step) => (
              <article key={step.number} className="flex flex-col gap-gutter-md">
                <div className="overflow-hidden rounded-md border border-outline-strong bg-soft-white">
                  <RecipeImage
                    src={step.image}
                    fallbackSrc={step.fallback}
                    alt={step.alt}
                    className="w-full aspect-[4/3] object-cover"
                  />
                </div>
                <div className="flex items-center gap-gutter-sm pt-gutter-xs">
                  <span className="font-headline text-headline-sm text-forest-green tabular-nums">
                    {step.number}
                  </span>
                  <span className="flex-1 h-px bg-outline-strong" aria-hidden="true" />
                </div>
                <h3 className="font-headline text-headline-sm text-charcoal">{step.title}</h3>
                <p className="font-body text-body-md text-muted-charcoal text-pretty">
                  {step.description}
                </p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* E. Why Andaaz Se? (Soft White) */}
      <section className="bg-soft-white border-y border-outline py-section-sm lg:py-section-lg">
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-gutter-xl lg:gap-gutter-2xl items-center">
            {/* Left Editorial Portrait */}
            <div className="lg:col-span-5">
              <figure className="bg-stone-grey border border-outline-strong rounded-lg p-gutter-sm shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)]">
                <div className="overflow-hidden rounded-md">
                  <RecipeImage
                    src={LANDING_IMAGES.whyPortrait}
                    fallbackSrc={HERITAGE_IMAGES.amrasPuri}
                    alt="Elderly Indian woman's hands gently mixing spices and dough in a hammered brass vessel"
                    className="w-full aspect-[3/4] object-cover"
                  />
                </div>
                <figcaption className="pt-gutter-sm px-gutter-xs pb-gutter-xs flex items-center justify-between">
                  <span className="font-handwritten text-handwritten-md text-burnt-copper-hover">
                    Every gesture tells a story
                  </span>
                  <svg
                    className="w-5 h-5 text-muted-sage shrink-0"
                    viewBox="0 0 24 24"
                    fill="none"
                    aria-hidden="true"
                  >
                    <path
                      d="M12 21C12 21 12 12 18 6C12 6 7 10 7 16C7 18.5 9 20.5 12 21Z"
                      stroke="currentColor"
                      strokeWidth="1.5"
                      strokeLinejoin="round"
                    />
                    <path
                      d="M12 21V11"
                      stroke="currentColor"
                      strokeWidth="1.5"
                      strokeLinecap="round"
                    />
                  </svg>
                </figcaption>
              </figure>
            </div>

            {/* Right Feature Highlights */}
            <div className="lg:col-span-7 flex flex-col gap-gutter-xl">
              <div className="flex flex-col gap-gutter-sm">
                <span className="font-label text-label-sm uppercase text-sage-text">
                  Why AI Andaaz Se
                </span>
                <h2 className="font-headline text-headline-lg-mobile lg:text-headline-lg text-charcoal text-balance">
                  More than ingredients. More than instructions.
                </h2>
              </div>

              <div className="flex flex-col divide-y divide-outline border-y border-outline">
                {WHY_POINTS.map((point) => (
                  <div
                    key={point.number}
                    className="py-gutter-lg flex flex-col sm:flex-row sm:items-baseline gap-gutter-sm sm:gap-gutter-lg"
                  >
                    <span className="font-label text-label-sm text-forest-green shrink-0 w-8 tabular-nums">
                      {point.number}
                    </span>
                    <div className="flex flex-col gap-gutter-xs">
                      <h3 className="font-headline text-headline-sm text-charcoal">
                        {point.title}
                      </h3>
                      <p className="font-body text-body-md text-muted-charcoal text-pretty">
                        {point.description}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* F. Featured Recipe (Stone Grey) */}
      <section id="featured-recipe" className="py-section-sm lg:py-section-lg bg-stone-grey">
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl">
          <div className="flex flex-col gap-gutter-sm mb-gutter-xl">
            <span className="font-label text-label-sm uppercase text-sage-text">
              From the Family Cookbook
            </span>
            <h2 className="font-headline text-headline-lg-mobile lg:text-headline-lg text-charcoal text-balance">
              A recipe worth passing down.
            </h2>
          </div>

          <article className="bg-soft-white text-charcoal border border-outline-strong rounded-lg shadow-[0_8px_24px_-6px_rgba(40,43,40,0.08)] overflow-hidden">
            <div className="grid grid-cols-1 lg:grid-cols-12 items-stretch">
              {/* Left Cookbook Photo Page */}
              <div className="lg:col-span-6 p-gutter-md lg:p-gutter-lg bg-forest-green border-b lg:border-b-0 lg:border-r border-forest-green-border flex flex-col justify-center">
                <div className="overflow-hidden rounded-md border border-forest-green-border">
                  <RecipeImage
                    src={LANDING_IMAGES.featuredHalwa}
                    fallbackSrc={HERITAGE_IMAGES.gajarHalwa}
                    alt="Grandmother's Gajar Ka Halwa served in a handcrafted brass bowl garnished with pistachios, almonds, and khoya"
                    className="w-full aspect-[4/3] object-cover"
                  />
                </div>
              </div>

              {/* Right Cookbook Editorial Page */}
              <div className="lg:col-span-6 p-gutter-xl lg:p-gutter-2xl flex flex-col justify-between gap-gutter-lg">
                <div className="flex flex-col gap-gutter-md">
                  <div className="flex items-center justify-between gap-gutter-md">
                    <span className="font-label text-label-sm uppercase text-sage-text">
                      Traditional Indian Dessert
                    </span>
                    <span className="font-label text-label-sm text-muted-charcoal tabular-nums">
                      Page 14
                    </span>
                  </div>

                  <h3 className="font-headline text-headline-md lg:text-headline-lg text-charcoal text-balance">
                    Grandmother&apos;s Gajar Ka Halwa
                  </h3>

                  <p className="font-body text-body-lg text-muted-charcoal text-pretty">
                    Slow-cooked carrots, milk, ghee and the familiar warmth of a winter kitchen. A
                    family favourite made with patience and generations of love.
                  </p>

                  <p className="font-handwritten text-handwritten-md text-burnt-copper-hover">
                    &ldquo;Best made slowly with red winter carrots and whole cardamom&rdquo;
                  </p>
                </div>

                <footer className="pt-gutter-lg border-t border-outline flex flex-wrap items-center justify-between gap-gutter-md">
                  <div className="flex items-center gap-gutter-sm">
                    <span
                      className="material-symbols-outlined text-[18px] text-muted-sage"
                      aria-hidden="true"
                    >
                      skillet
                    </span>
                    <span className="font-body text-body-sm text-muted-charcoal">
                      Contributor: <strong className="font-medium text-charcoal">Grandma&apos;s kitchen</strong>
                    </span>
                  </div>

                  <button
                    type="button"
                    onClick={onExploreFeaturedRecipe}
                    className="inline-flex items-center justify-center gap-2 px-gutter-lg py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface-card whitespace-nowrap cursor-pointer"
                  >
                    <span>Explore This Recipe</span>
                  </button>
                </footer>
              </div>
            </div>
          </article>
        </div>
      </section>

      {/* G. Closing CTA (Deep Forest Green) */}
      <section
        id="preserve"
        className="bg-forest-green border-t border-forest-green-border py-section-sm lg:py-section-lg"
      >
        <div className="max-w-[1200px] mx-auto px-page-margin lg:px-gutter-2xl">
          <div className="bg-soft-white border border-forest-green-border rounded-lg p-gutter-xl lg:p-gutter-2xl text-center max-w-3xl mx-auto shadow-[0_8px_24px_-6px_rgba(40,43,40,0.12)] flex flex-col items-center gap-gutter-lg">
            <svg
              className="w-8 h-8 text-muted-sage"
              viewBox="0 0 32 32"
              fill="none"
              aria-hidden="true"
            >
              <path
                d="M16 4C16 4 16 14 23 20C16 20 9 16 9 10C9 7 12 4.5 16 4Z"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinejoin="round"
              />
              <path
                d="M16 28V12"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
              />
              <path d="M7 24H25" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
            </svg>

            <h2 className="font-headline text-headline-lg-mobile lg:text-headline-lg text-charcoal text-balance max-w-xl">
              Someone in your family knows a recipe worth remembering.
            </h2>

            <p className="font-body text-body-lg text-muted-charcoal max-w-lg text-pretty">
              Start preserving the flavours and stories that make your family unique.
            </p>

            <button
              type="button"
              onClick={() => onNavigate('preserve')}
              className="inline-flex items-center justify-center gap-2 px-gutter-xl py-3.5 rounded-sm bg-primary text-on-primary font-label text-label-lg transition-colors duration-state-change ease-state-change hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface-card whitespace-nowrap cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                mic
              </span>
              <span>Preserve Your First Recipe</span>
            </button>
          </div>
        </div>
      </section>
    </main>
  );
}
