import type { RecipeRecord } from '../types/recipe';

export function GeneratedRecipeNotices({ recipe }: { recipe: RecipeRecord }) {
  const noGeneratedData = recipe.generatedRecipeLoaded && !recipe.generatedRecipePresent;
  const sourceMedia = (recipe.sourceMediaIds || []).map((id) => recipe.mediaAssets.find((asset) => asset.registeredAsset?.sample_id === id)?.name || id);
  const warnings = [...(recipe.processingWarnings || []), ...(recipe.generatedRecipeWarnings || [])];
  const hasDetails = warnings.length || recipe.missingInformation?.length || recipe.uncertainties?.length || recipe.backendRecipeError || recipe.processingErrorMessage || noGeneratedData || recipe.generatedRecipeReviewStatus || sourceMedia.length;
  if (!hasDetails) return null;

  return (
    <section className={`rounded-lg border p-gutter-lg flex flex-col gap-gutter-sm ${recipe.processingJobStatus === 'partially_completed' ? 'border-burnt-copper/60 bg-burnt-copper/5' : 'border-outline-strong bg-soft-white'}`} aria-label="Backend recipe processing details">
      <div className="flex flex-wrap items-center gap-2">
        <strong className="font-label text-label-md text-charcoal">
          {recipe.processingJobStatus === 'partially_completed' ? 'Partial processing result' : 'Backend recipe data'}
        </strong>
        {recipe.generatedRecipeReviewStatus && <span className="font-label text-label-sm text-muted-charcoal">{recipe.generatedRecipeReviewStatus.replaceAll('_', ' ')}</span>}
        {recipe.detectedLanguages && recipe.detectedLanguages.length > 0 && <span className="font-label text-label-sm text-muted-charcoal">Languages: {recipe.detectedLanguages.join(', ')}</span>}
      </div>
      {noGeneratedData && <p className="font-body text-body-sm text-muted-charcoal">The backend did not return a generated recipe. Available evidence and your existing draft are retained.</p>}
      {recipe.backendRecipeError && <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">Could not refresh backend recipe data: {recipe.backendRecipeError}</p>}
      {recipe.processingErrorMessage && <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">{recipe.processingErrorCode ? `${recipe.processingErrorCode}: ` : ''}{recipe.processingErrorMessage}</p>}
      {sourceMedia.length > 0 && <div><span className="font-label text-label-sm text-muted-charcoal">Source media</span><ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal">{sourceMedia.map((name) => <li key={name}>{name}</li>)}</ul></div>}
      {warnings.length > 0 && <div><span className="font-label text-label-sm text-muted-charcoal">Warnings</span><ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal">{[...new Set(warnings)].map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
      {!!recipe.missingInformation?.length && <div><span className="font-label text-label-sm text-muted-charcoal">Missing information</span><ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal">{recipe.missingInformation.map((item) => <li key={item}>{item}</li>)}</ul></div>}
      {!!recipe.uncertainties?.length && <div><span className="font-label text-label-sm text-muted-charcoal">Uncertainties</span><ul className="list-disc pl-5 font-body text-body-sm text-muted-charcoal">{recipe.uncertainties.map((item) => <li key={item}>{item}</li>)}</ul></div>}
    </section>
  );
}
