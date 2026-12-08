import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  DEFAULT_HIGHLIGHT_PROMPT,
  USER_DIRECTION_BLOCK,
  USER_DIRECTION_REMINDER,
  buildHighlightPrompt
} from '@/lib/prompts';

function extractPythonTripleQuoted(pySource: string, constName: string): string {
  const marker = `${constName} = """`;
  const start = pySource.indexOf(marker);
  if (start === -1) throw new Error(`Missing constant ${constName}`);
  const bodyStart = start + marker.length;
  const end = pySource.indexOf('"""', bodyStart);
  if (end === -1) throw new Error(`Unterminated constant ${constName}`);
  return pySource.slice(bodyStart, end).replace(/\r\n/g, '\n');
}

describe('Locked Production Highlight Prompts', () => {
  const pyCorePath = path.resolve(process.cwd(), 'larcclipper_core/prompts.py');
  const pySource = fs.readFileSync(pyCorePath, 'utf8');

  it('matches DEFAULT_HIGHLIGHT_PROMPT byte-for-byte with larcclipper_core/prompts.py', () => {
    const expected = extractPythonTripleQuoted(pySource, 'DEFAULT_HIGHLIGHT_PROMPT');
    expect(DEFAULT_HIGHLIGHT_PROMPT).toBe(expected);
  });

  it('matches USER_DIRECTION_BLOCK byte-for-byte with larcclipper_core/prompts.py', () => {
    const expected = extractPythonTripleQuoted(pySource, 'USER_DIRECTION_BLOCK');
    expect(USER_DIRECTION_BLOCK).toBe(expected);
  });

  it('matches USER_DIRECTION_REMINDER byte-for-byte with larcclipper_core/prompts.py', () => {
    const expected = extractPythonTripleQuoted(pySource, 'USER_DIRECTION_REMINDER');
    expect(USER_DIRECTION_REMINDER).toBe(expected);
  });

  it('keeps Standard 60-120s output identical to literal replacement without mangling JSON braces', () => {
    const out = buildHighlightPrompt({
      numClips: 6,
      outputLanguage: 'Indonesian',
      videoContext: 'Podcast Sore',
      transcript: '[00:12:15] Halo',
      durationPreset: 'standard'
    });
    expect(out).toContain('return EXACTLY 6 segments.');
    expect(out).toContain('* Every clip MUST run 60-120 seconds.');
    expect(out).toContain('* Aim for 85-95 seconds.');
    expect(out).toContain('[{"start_time":"HH:MM:SS,mmm"');
    expect(out).not.toContain('USER DIRECTION (HIGHEST PRIORITY)');
  });

  it('adapts ONLY duration numbers for non-standard presets and Auto', () => {
    const shortOut = buildHighlightPrompt({
      numClips: 5,
      outputLanguage: 'Indonesian',
      videoContext: 'Podcast',
      transcript: '[00:01:00] Test',
      durationPreset: '15_45'
    });
    expect(shortOut).toContain('* Every clip MUST run 15-45 seconds.');
    expect(shortOut).toContain('* Aim for 25-35 seconds.');
    expect(shortOut).toContain('Shorter than 15 seconds');
    expect(shortOut).toContain('Longer than 45 seconds');

    const autoOut = buildHighlightPrompt({
      numClips: 5,
      outputLanguage: 'English',
      videoContext: 'Podcast',
      transcript: '[00:01:00] Test',
      durationPreset: 'auto'
    });
    expect(autoOut).toContain('* Every clip MUST run 15-180 seconds.');
    expect(autoOut).toContain('natural length within 15-180 seconds.');
  });

  it('injects USER_DIRECTION_BLOCK and appends USER_DIRECTION_REMINDER when direction is given', () => {
    const out = buildHighlightPrompt({
      numClips: 4,
      outputLanguage: 'Indonesian',
      videoContext: 'Podcast',
      transcript: '[00:21:30] Fokus bisnis',
      userDirection: 'Ambil rentang 21:30 - 22:25 sebagai clip pertama'
    });
    expect(out).toContain('USER DIRECTION (HIGHEST PRIORITY)');
    expect(out).toContain('FINAL CHECK ON THE USER\'S DIRECTION (DO NOT SKIP)');
    expect(out).toContain('Ambil rentang 21:30 - 22:25 sebagai clip pertama');
  });

  it('supports Auto clip count mode letting AI decide 1-20 clips without hardcoding 5', () => {
    const autoCountPrompt = buildHighlightPrompt({
      numClips: 0,
      outputLanguage: 'Indonesian',
      videoContext: 'Podcast Panjang',
      transcript: '[00:01:00] Halo',
      durationPreset: 'standard'
    });
    expect(autoCountPrompt).toContain('automatically decide the optimal number of segments');
    expect(autoCountPrompt).not.toContain('EXACTLY 0 segments.');
    expect(autoCountPrompt).not.toContain('EXACTLY 5 segments.');
    expect(autoCountPrompt).not.toContain('{num_clips}');
    expect(autoCountPrompt).toContain('Between 1 and 20 genuinely strong, non-overlapping objects');
  });
});
