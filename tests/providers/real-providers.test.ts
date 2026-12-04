import { describe, expect, it } from 'vitest';
import { defaultProviderRegistry } from '../../packages/ai-providers/src/index.js';

describe('Real AI Provider Integration Tests (run when API keys are set)', () => {
  it.skipIf(!process.env.GEMINI_API_KEY)('connects to real Gemini API', async () => {
    const gemini = defaultProviderRegistry.get('gemini')!;
    const res = await gemini.testConnection();
    expect(res.ok).toBe(true);
  });

  it.skipIf(!process.env.GROQ_API_KEY)('connects to real Groq API', async () => {
    const groq = defaultProviderRegistry.get('groq')!;
    const res = await groq.testConnection();
    expect(res.ok).toBe(true);
  });
});
