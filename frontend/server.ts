import 'dotenv/config';
import express from 'express';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { GoogleGenAI } from '@google/genai';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const app = express();
const PORT = Number(process.env.PORT) || 3000;

app.use(express.json({ limit: '15mb' }));

function getGeminiClient(): GoogleGenAI | null {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey || apiKey === 'MY_GEMINI_API_KEY') {
    return null;
  }
  return new GoogleGenAI({
    apiKey,
    httpOptions: { headers: { 'User-Agent': 'aistudio-build' } },
  });
}

interface UploadedMediaFile {
  name: string;
  mimeType: string;
  dataBase64: string;
}

interface ProcessRecipeBody {
  title?: string;
  familyMember?: string;
  region?: string;
  notes?: string;
  mediaTypes?: string[];
  files?: UploadedMediaFile[];
}

const RECIPE_SCHEMA = {
  type: 'object',
  properties: {
    title: { type: 'string' },
    familyStory: { type: 'string' },
    handwrittenNote: { type: 'string' },
    region: { type: 'string' },
    prepTime: { type: 'string' },
    cookTime: { type: 'string' },
    serves: { type: 'string' },
    originalConversation: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          quote: { type: 'string' },
          translation: { type: 'string' },
        },
        required: ['quote', 'translation'],
      },
    },
    ingredients: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          name: { type: 'string' },
          quantity: { type: 'string' },
          originalExpression: { type: 'string' },
          uncertain: { type: 'boolean' },
          confidenceNote: { type: 'string' },
        },
        required: ['name', 'quantity', 'originalExpression', 'uncertain', 'confidenceNote'],
      },
    },
    steps: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          stepNumber: { type: 'integer' },
          title: { type: 'string' },
          instruction: { type: 'string' },
          technique: { type: 'string' },
          sensoryCue: { type: 'string' },
          durationHint: { type: 'string' },
        },
        required: ['stepNumber', 'title', 'instruction', 'technique', 'sensoryCue', 'durationHint'],
      },
    },
    techniques: {
      type: 'array',
      items: { type: 'string' },
    },
    sensoryCues: {
      type: 'array',
      items: { type: 'string' },
    },
    uncertainItems: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          item: { type: 'string' },
          note: { type: 'string' },
          suggestedQuestion: { type: 'string' },
        },
        required: ['item', 'note', 'suggestedQuestion'],
      },
    },
  },
  required: [
    'title',
    'familyStory',
    'handwrittenNote',
    'region',
    'prepTime',
    'cookTime',
    'serves',
    'originalConversation',
    'ingredients',
    'steps',
    'techniques',
    'sensoryCues',
    'uncertainItems',
  ],
};

app.get('/api/health', (_req, res) => {
  res.json({ ok: true });
});

app.post('/api/process-recipe', async (req, res) => {
  try {
    const body = req.body as ProcessRecipeBody;
    const title = (body.title || '').trim();
    const familyMember = (body.familyMember || 'Family Kitchen').trim();
    const region = (body.region || '').trim();
    const notes = (body.notes || '').trim();
    const files = Array.isArray(body.files) ? body.files : [];

    if (!title && !notes && files.length === 0) {
      return res.status(400).json({
        error: 'Please provide a recipe title, spoken memories, or at least one media file.',
      });
    }

    const ai = getGeminiClient();
    if (!ai) {
      return res.status(503).json({
        error:
          'Recipe processing is not configured yet. Please ensure GEMINI_API_KEY is set in Settings > Secrets.',
      });
    }

    const contentBlocks: Array<
      | { type: 'text'; text: string }
      | { type: 'image'; mime_type: string; data: string }
      | { type: 'audio'; mime_type: string; data: string }
      | { type: 'video'; mime_type: string; data: string }
    > = [];

    for (const file of files.slice(0, 4)) {
      if (!file?.dataBase64 || !file?.mimeType) continue;
      if (file.mimeType.startsWith('image/')) {
        contentBlocks.push({
          type: 'image',
          mime_type: file.mimeType,
          data: file.dataBase64,
        });
      } else if (file.mimeType.startsWith('audio/')) {
        contentBlocks.push({
          type: 'audio',
          mime_type: file.mimeType,
          data: file.dataBase64,
        });
      } else if (file.mimeType.startsWith('video/')) {
        contentBlocks.push({
          type: 'video',
          mime_type: file.mimeType,
          data: file.dataBase64,
        });
      }
    }

    const promptText = [
      `Recipe Title: ${title || 'Untitled Family Recipe'}`,
      `Shared By: ${familyMember}`,
      region ? `Regional Tradition: ${region}` : '',
      notes
        ? `Original Memories / Transcript:\n${notes}`
        : 'No written transcript provided — please analyze the attached media carefully.',
      '',
      'Extract and organize this family recipe faithfully.',
      'Critical rules:',
      '1. Preserve every original spoken expression, idiom, or regional term verbatim (e.g., "andaaz se", "mutthi bhar", "dheemi aanch par", "a pinch by feel").',
      '2. NEVER silently invent exact measurements if the speaker did not specify them. Instead, set quantity to "Needs confirmation" or the approximate phrase given, set uncertain: true, and add an entry in uncertainItems with a warm, clear question for the family member to confirm.',
      '3. Capture rich sensory cues (aroma, texture, sound, visual color) inside steps and sensoryCues.',
      '4. Write a short, heartfelt handwrittenNote (1 sentence, under 16 words) suitable for a recipe card margin.',
      '5. Write a warm familyStory headnote (2-3 sentences).',
    ]
      .filter(Boolean)
      .join('\n');

    contentBlocks.push({ type: 'text', text: promptText });

    const interaction = await ai.interactions.create({
      model: 'gemini-helium',
      input: contentBlocks,
      system_instruction:
        'You are an empathetic culinary archivist for AI Andaaz Se. Your mission is to preserve family recipes exactly as elders share them, honoring original language and sensory cooking wisdom without inventing missing numbers.',
      store: false,
      response_format: {
        type: 'text',
        mime_type: 'application/json',
        schema: RECIPE_SCHEMA,
      },
    });

    const rawText = interaction.output_text?.trim();
    if (!rawText) {
      return res.status(502).json({
        error: 'The recipe processor returned an empty response. Please try again.',
      });
    }

    const parsed = JSON.parse(rawText);
    return res.json({ recipe: parsed });
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : 'Unexpected server error.';
    const status = (err as { status?: number })?.status;
    if (status === 403 || status === 400) {
      return res.status(status).json({
        error: `Unable to process recipe right now (${message}). Please check your API key in Settings > Secrets.`,
      });
    }
    if (status === 429) {
      return res.status(429).json({
        error: 'Processing quota temporarily reached. Please wait a moment and try again.',
      });
    }
    return res.status(500).json({
      error: `We could not finish processing your memories: ${message}`,
    });
  }
});

async function startServer() {
  const isProd = process.env.NODE_ENV === 'production';

  if (!isProd) {
    const { createServer: createViteServer } = await import('vite');
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.resolve(__dirname, 'dist');
    if (fs.existsSync(distPath)) {
      app.use(express.static(distPath));
      app.get('*', (_req, res) => {
        res.sendFile(path.join(distPath, 'index.html'));
      });
    }
  }

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`AI Andaaz Se server listening on http://localhost:${PORT}`);
  });
}

startServer().catch((err) => {
  console.error('Failed to start server:', err);
  process.exit(1);
});
