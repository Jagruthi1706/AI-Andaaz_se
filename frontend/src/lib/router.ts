import type { AppView } from '../types/recipe';

export interface RouteMatch {
  view: AppView;
  recipeId?: string;
}

export function parseRoute(pathname: string): RouteMatch {
  const clean = pathname.replace(/\/+$/, '') || '/';

  if (clean === '/' || clean === '/home') {
    return { view: 'home' };
  }
  if (clean === '/recipes') {
    return { view: 'my-recipes' };
  }
  if (clean === '/create') {
    return { view: 'preserve' };
  }

  const processingMatch = clean.match(/^\/recipes\/([^/]+)\/processing$/);
  if (processingMatch) {
    return { view: 'processing', recipeId: decodeURIComponent(processingMatch[1]) };
  }

  const reviewMatch = clean.match(/^\/recipes\/([^/]+)\/review$/);
  if (reviewMatch) {
    return { view: 'review', recipeId: decodeURIComponent(reviewMatch[1]) };
  }

  const detailMatch = clean.match(/^\/recipes\/([^/]+)$/);
  if (detailMatch) {
    return { view: 'detail', recipeId: decodeURIComponent(detailMatch[1]) };
  }

  return { view: 'home' };
}

export function buildPath(view: AppView, recipeId?: string): string {
  switch (view) {
    case 'home':
      return '/';
    case 'my-recipes':
      return '/recipes';
    case 'preserve':
      return '/create';
    case 'processing':
      return recipeId ? `/recipes/${encodeURIComponent(recipeId)}/processing` : '/recipes';
    case 'review':
      return recipeId ? `/recipes/${encodeURIComponent(recipeId)}/review` : '/recipes';
    case 'detail':
      return recipeId ? `/recipes/${encodeURIComponent(recipeId)}` : '/recipes';
    default:
      return '/';
  }
}
