import fs from 'node:fs';
import path from 'node:path';
import type { RecapScript, SubtitleStyle } from '@mrs/shared';

function formatSrtTime(sec: number): string {
  const s = Math.max(0, sec);
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = Math.floor(s % 60);
  const ms = Math.round((s - Math.floor(s)) * 1000);
  return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')},${String(ms).padStart(3, '0')}`;
}

function formatAssTime(sec: number): string {
  const s = Math.max(0, sec);
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = Math.floor(s % 60);
  const cs = Math.min(99, Math.round((s - Math.floor(s)) * 100));
  return `${hrs}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${String(cs).padStart(2, '0')}`;
}

function wrapCaptionLines(text: string, maxCharsPerLine: number): string {
  const words = text.trim().split(/\s+/);
  const lines: string[] = [];
  let current = '';
  for (const w of words) {
    if (current.length + w.length + 1 > maxCharsPerLine && current.length > 0) {
      lines.push(current);
      current = w;
    } else {
      current = current ? `${current} ${w}` : w;
    }
  }
  if (current) lines.push(current);
  return lines.slice(0, 3).join('\\N');
}

export interface GeneratedSubtitles {
  srtPath: string;
  assPath: string;
  cueCount: number;
}

export function generateSubtitles(
  script: RecapScript,
  outputDir: string,
  style: SubtitleStyle,
  width: number,
  height: number
): GeneratedSubtitles {
  fs.mkdirSync(outputDir, { recursive: true });
  const srtPath = path.join(outputDir, 'subtitles.srt');
  const assPath = path.join(outputDir, 'subtitles.ass');

  const isVertical = height > width;
  const maxChars = isVertical ? 26 : 46;
  const fontSize =
    style === 'bold-shorts' || style === 'karaoke-highlight'
      ? isVertical
        ? 58
        : 48
      : isVertical
        ? 44
        : 36;
  const marginV = isVertical ? Math.round(height * 0.18) : Math.round(height * 0.08);
  const primaryColor = style === 'karaoke-highlight' ? '&H0000E5FF' : '&H00FFFFFF';
  const secondaryColor = '&H00FFFFFF';

  const srtLines: string[] = [];
  const assEvents: string[] = [];

  let cursor = 0;
  let cueIndex = 0;

  for (const block of script.blocks) {
    const startSec = typeof block.startSec === 'number' ? block.startSec : cursor;
    const dur = block.actualDurationSec ?? block.estimatedDurationSec;
    const endSec = typeof block.endSec === 'number' ? block.endSec : startSec + dur;
    cursor = endSec;

    const cleanText = block.text.replace(/\s+/g, ' ').trim();
    if (!cleanText) continue;

    cueIndex += 1;
    srtLines.push(`${cueIndex}`);
    srtLines.push(`${formatSrtTime(startSec)} --> ${formatSrtTime(endSec)}`);
    srtLines.push(cleanText);
    srtLines.push('');

    let assText = wrapCaptionLines(cleanText, maxChars);
    if (style === 'karaoke-highlight') {
      const words = cleanText.split(/\s+/);
      const totalCs = Math.max(10, Math.round((endSec - startSec) * 100));
      const perWordCs = Math.max(5, Math.floor(totalCs / Math.max(1, words.length)));
      assText = words.map((w) => `{\\k${perWordCs}}${w}`).join(' ');
    }

    assEvents.push(
      `Dialogue: 0,${formatAssTime(startSec)},${formatAssTime(endSec)},Default,,0,0,0,,${assText}`
    );
  }

  const assHeader = `[Script Info]
Title: ${script.title}
ScriptType: v4.00+
PlayResX: ${width}
PlayResY: ${height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,${fontSize},${primaryColor},${secondaryColor},&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,40,40,${marginV},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
${assEvents.join('\n')}
`;

  fs.writeFileSync(srtPath, srtLines.join('\n'), 'utf8');
  fs.writeFileSync(assPath, assHeader, 'utf8');

  return { srtPath, assPath, cueCount: cueIndex };
}
