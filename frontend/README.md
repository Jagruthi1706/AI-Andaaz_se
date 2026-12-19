# AI Andaaz Se

> *"Recipes are instructions. Traditions are stories."*

Frontend web application for **AI Andaaz Se**, a family recipe preservation platform built with **React**, **Vite**, **TypeScript**, and **Tailwind CSS v4**.

## Routes

- `/` — Landing & Home page
- `/recipes` — Family Recipe Collection
- `/create` — Preserve a Recipe (audio recording, audio/video/photo uploads, draft saving)
- `/recipes/:id/processing` — Recipe Processing Timeline
- `/recipes/:id/review` — Two-Column Review & Verification Workspace
- `/recipes/:id` — Verified Recipe Detail & Printable Cookbook View

Invalid or missing recipe IDs render a graceful not-found screen.

## Requirements

- Node.js 18+ (20+ recommended)
- npm 9+

## Environment Setup

Copy `.env.example` to `.env` before running locally:

```bash
cp .env.example .env
```

Environment variables:

- `VITE_API_BASE_URL` — FastAPI backend base URL (default in `.env.example`: `http://localhost:8000`). Leave blank if routing requests to a relative `/api` path.
- `GEMINI_API_KEY` — Optional; only used if running the included Express proxy server (`server.ts`). Never expose this in client-side `VITE_*` variables.
- `APP_URL` — Optional hosted application URL used by the preview server.

> `.env` files containing real keys are excluded by `.gitignore`.

## Installation

```bash
npm install
```

## Development

Run the full dev server (Express + Vite SPA middleware on port `3000`):

```bash
npm run dev
```

Or run the Vite frontend server directly (useful when connecting straight to your FastAPI backend at `http://localhost:8000`):

```bash
npx vite --port 3000
```

## Type Check & Build

Run TypeScript validation:

```bash
npm run lint
```

Build the production bundle into `dist/` (also copies `/src/assets` into `dist/src/assets` automatically via Vite):

```bash
npm run build
```

## Preview Production Build

Preview the built frontend SPA with Vite:

```bash
npm run preview
```

For production serving via the included Express server (handles SPA fallback for all routes and optional `/api` routes):

```bash
NODE_ENV=production npm start
```

*(Note: `npm start` executes `node server.ts`, which requires a Node.js version supporting native TypeScript execution or running via `npx tsx server.ts`.)*

## Project Structure

- `index.html` — Entry HTML, metadata, and Google Fonts (`Playfair Display`, `Inter`, `Caveat`, `Material Symbols Outlined`)
- `src/main.tsx` — React entry point
- `src/index.css` — Tailwind CSS v4 imports and design tokens
- `src/App.tsx` — Client-side route management, `localStorage` persistence, and view orchestration
- `src/lib/router.ts` — History API route parser/builder for all six screens
- `src/services/recipeApi.ts` — Isolated API client targeting `${VITE_API_BASE_URL}/api/process-recipe`
- `src/types/recipe.ts` — Shared TypeScript interfaces
- `src/data/seedRecipes.ts` — Sample demonstration cookbook entries (`isSample: true`)
- `src/components/` — Page views and shared layout components
- `src/assets/images/` — Local heritage photography used across the application
- `server.ts` — Optional Express dev/prod server with SPA fallback and `/api/process-recipe` proxy

## Persistence Notes

- Recipe text, edits, confirmation statuses, and media metadata persist locally in `localStorage` (`ai_andaaz_se_recipes_v2`).
- Temporary recorded/uploaded media `blob:` previews are not persisted across browser refreshes until connected to backend media storage.
