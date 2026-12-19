import { useEffect } from 'react';

interface PrivacyModalProps {
  open: boolean;
  onClose: () => void;
}

export function PrivacyModal({ open, onClose }: PrivacyModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="privacy-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-gutter-md bg-charcoal/60"
      onClick={onClose}
    >
      <div
        className="w-full max-w-lg rounded-lg bg-soft-white border border-outline-strong p-gutter-xl shadow-[0_16px_40px_-8px_rgba(40,43,40,0.22)] flex flex-col gap-gutter-md"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-gutter-md pb-gutter-sm border-b border-outline">
          <div className="flex flex-col gap-1">
            <span className="font-label text-label-sm uppercase text-sage-text">
              Privacy &amp; Trust
            </span>
            <h2 id="privacy-modal-title" className="font-headline text-headline-sm text-charcoal">
              Your family memories remain yours
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close privacy dialog"
            className="w-9 h-9 rounded-sm border border-outline-strong flex items-center justify-center text-charcoal hover:bg-stone-grey transition-colors cursor-pointer"
          >
            <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
              close
            </span>
          </button>
        </div>

        <div className="flex flex-col gap-gutter-sm font-body text-body-sm text-muted-charcoal">
          <p>
            Recipes you review, edit, and save in AI Andaaz Se are stored locally in your browser so
            your heirloom collection remains accessible without an account.
          </p>
          <p>
            When you submit new cooking notes or media for processing, requests are processed
            statelessly so your family recordings and stories are not retained after generating the
            editable recipe draft.
          </p>
          <p>
            We never invent missing measurements — approximate expressions such as &ldquo;andaaz
            se&rdquo; or &ldquo;mutthi bhar&rdquo; are always kept verbatim and flagged for your
            confirmation.
          </p>
        </div>

        <div className="pt-gutter-sm flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="px-gutter-lg py-2.5 rounded-sm bg-forest-green text-on-forest font-label text-label-lg hover:bg-forest-green-hover transition-colors cursor-pointer"
          >
            Understood
          </button>
        </div>
      </div>
    </div>
  );
}
