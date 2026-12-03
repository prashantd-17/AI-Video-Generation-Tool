import crypto from 'node:crypto';

/**
 * Word-boundary-aware Hindi / Hinglish profanity (gaali) validation.
 * Uses Unicode-aware Devanagari + Latin word boundaries so substrings inside
 * benign words (e.g., "साला" inside "मसाला") are NEVER falsely flagged.
 */
const GAALI_TERMS_DEVANAGARI = [
  'साला',
  'साली',
  'साले',
  'कमीना',
  'कमीने',
  'हरामखोर',
  'हरामी',
  'चूतिया',
  'बहनचोद',
  'मादरचोद',
  'भोसड़ी',
  'भोसड़ीके',
  'गांडू',
  'लौड़े',
];

const GAALI_TERMS_LATIN = [
  'saala',
  'saali',
  'saale',
  'kamina',
  'harami',
  'chutiya',
  'bhenchod',
  'madarchod',
  'bhosdike',
  'gandu',
];

const DEVANAGARI_CHAR = '[\u0900-\u097F]';

export interface GaaliValidationResult {
  valid: boolean;
  foundTerms: string[];
}

export function validateHindiGaalis(
  text: string,
  allowGaalis: boolean
): GaaliValidationResult {
  if (allowGaalis) {
    return { valid: true, foundTerms: [] };
  }

  const found: string[] = [];

  for (const term of GAALI_TERMS_DEVANAGARI) {
    // Match term only when NOT preceded or followed by another Devanagari letter/matra
    const pattern = new RegExp(`(?<!${DEVANAGARI_CHAR})${term}(?!${DEVANAGARI_CHAR})`, 'gu');
    if (pattern.test(text)) {
      found.push(term);
    }
  }

  for (const term of GAALI_TERMS_LATIN) {
    const pattern = new RegExp(`(?<![A-Za-z0-9_])${term}(?![A-Za-z0-9_])`, 'gi');
    if (pattern.test(text)) {
      found.push(term);
    }
  }

  return {
    valid: found.length === 0,
    foundTerms: found,
  };
}

export function sanitizeHindiGaalis(text: string): string {
  let result = text;
  const replacements: Record<string, string> = {
    साला: 'यार',
    साली: 'अरे',
    साले: 'यार',
    कमीना: 'चालाक',
    कमीने: 'चालाक',
    हरामखोर: 'धोखेबाज़',
    हरामी: 'धोखेबाज़',
    चूतिया: 'बेवकूफ़',
    बहनचोद: 'अरे भाई',
    मादरचोद: 'अरे यार',
    भोसड़ी: 'अरे',
    भोसड़ीके: 'अरे भाई',
    गांडू: 'बेवकूफ़',
    लौड़े: 'यार',
  };

  for (const [term, replacement] of Object.entries(replacements)) {
    const pattern = new RegExp(`(?<!${DEVANAGARI_CHAR})${term}(?!${DEVANAGARI_CHAR})`, 'gu');
    result = result.replace(pattern, replacement);
  }
  return result;
}

export function applyCharacterNameMapping(
  text: string,
  nameMap: Record<string, string>
): string {
  let out = text;
  const entries = Object.entries(nameMap)
    .filter(([from, to]) => from.trim().length > 0 && to.trim().length > 0)
    .sort((a, b) => b[0].length - a[0].length);

  for (const [from, to] of entries) {
    const escaped = from.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const regex = new RegExp(`(?<![\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])`, 'gu');
    out = out.replace(regex, to);
  }
  return out;
}

export function computeCacheSignature(parts: Record<string, unknown>): string {
  const canonical = JSON.stringify(parts, Object.keys(parts).sort());
  return crypto.createHash('sha256').update(canonical).digest('hex').slice(0, 24);
}

const SECRET_KEYS = ['API_KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'KEY'];

export function redactSecrets(input: string): string {
  let out = input;
  for (const [key, val] of Object.entries(process.env)) {
    if (!val || val.length < 6) continue;
    if (SECRET_KEYS.some((k) => key.toUpperCase().includes(k))) {
      out = out.split(val).join('[REDACTED]');
    }
  }
  return out;
}

export function resolveAspectDimensions(
  aspectRatio: '16:9' | '9:16' | '1:1' | '4:5',
  maxWidth = 1280
): { width: number; height: number } {
  switch (aspectRatio) {
    case '9:16': {
      const width = Math.min(maxWidth, 1080);
      const height = Math.round((width * 16) / 9 / 2) * 2;
      return { width: Math.round(width / 2) * 2, height };
    }
    case '1:1': {
      const size = Math.round(Math.min(maxWidth, 1080) / 2) * 2;
      return { width: size, height: size };
    }
    case '4:5': {
      const width = Math.round(Math.min(maxWidth, 1080) / 2) * 2;
      const height = Math.round(((width * 5) / 4) / 2) * 2;
      return { width, height };
    }
    case '16:9':
    default: {
      const width = Math.round(maxWidth / 2) * 2;
      const height = Math.round(((width * 9) / 16) / 2) * 2;
      return { width, height };
    }
  }
}
