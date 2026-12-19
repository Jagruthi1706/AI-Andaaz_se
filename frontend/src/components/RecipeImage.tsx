import { useEffect, useState } from 'react';

interface RecipeImageProps {
  src: string;
  alt: string;
  fallbackSrc?: string;
  className?: string;
}

export function RecipeImage({
  src,
  alt,
  fallbackSrc,
  className = 'w-full h-full object-cover',
}: RecipeImageProps) {
  const [currentSrc, setCurrentSrc] = useState(src);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    setCurrentSrc(src);
    setFailed(false);
  }, [src]);

  const handleError = () => {
    if (fallbackSrc && currentSrc !== fallbackSrc) {
      setCurrentSrc(fallbackSrc);
      return;
    }
    setFailed(true);
  };

  if (failed || !currentSrc) {
    return (
      <div
        role="img"
        aria-label={alt}
        className="w-full h-full bg-gradient-to-br from-stone-grey via-soft-white to-stone-grey flex flex-col items-center justify-center gap-2 p-4 text-center"
      >
        <span className="material-symbols-outlined text-[32px] text-sage-text" aria-hidden="true">
          menu_book
        </span>
        <span className="font-headline text-body-sm text-charcoal line-clamp-2">{alt}</span>
      </div>
    );
  }

  return (
    <img
      src={currentSrc}
      alt={alt}
      referrerPolicy="no-referrer"
      onError={handleError}
      className={className}
    />
  );
}
