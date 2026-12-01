import { describe, expect, it } from 'vitest';
import i18n from '@/i18n';
import { enLocale } from '@/i18n/locales/en';
import { idLocale } from '@/i18n/locales/id';

function collectKeys(obj: Record<string, unknown>, prefix = ''): string[] {
  const keys: string[] = [];
  for (const [k, v] of Object.entries(obj)) {
    const full = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) {
      keys.push(...collectKeys(v as Record<string, unknown>, full));
    } else {
      keys.push(full);
    }
  }
  return keys.sort();
}

describe('i18n Locale Parity & English Default', () => {
  it('defaults to English (en) on initialization', () => {
    expect(i18n.language).toBe('en');
  });

  it('keeps 100% identical translation keys between enLocale and idLocale', () => {
    const enKeys = collectKeys(enLocale as unknown as Record<string, unknown>);
    const idKeys = collectKeys(idLocale as unknown as Record<string, unknown>);
    expect(idKeys).toEqual(enKeys);
  });

  it('has no empty translation strings in either locale', () => {
    const checkNonEmpty = (obj: Record<string, unknown>, path = '') => {
      for (const [k, v] of Object.entries(obj)) {
        const full = path ? `${path}.${k}` : k;
        if (typeof v === 'string') {
          expect(v.trim().length, `Empty string at ${full}`).toBeGreaterThan(0);
        } else if (Array.isArray(v)) {
          expect(v.length, `Empty array at ${full}`).toBeGreaterThan(0);
        } else if (v && typeof v === 'object') {
          checkNonEmpty(v as Record<string, unknown>, full);
        }
      }
    };
    checkNonEmpty(enLocale as unknown as Record<string, unknown>, 'en');
    checkNonEmpty(idLocale as unknown as Record<string, unknown>, 'id');
  });

  it('uses clean Dependencies labels without Portable wording in Settings and Onboarding', () => {
    expect(enLocale.settings.sections.engine).toBe('Dependencies');
    expect(enLocale.settings.engineTitle).toBe('Dependencies');
    expect(enLocale.settings.binariesFolderLabel.toLowerCase()).not.toContain('portable');
    expect(enLocale.onboarding.step4Title.toLowerCase()).not.toContain('portable');

    expect(idLocale.settings.sections.engine).toBe('Dependensi');
    expect(idLocale.settings.engineTitle).toBe('Dependensi');
    expect(idLocale.settings.binariesFolderLabel.toLowerCase()).not.toContain('portabel');
    expect(idLocale.onboarding.step4Title.toLowerCase()).not.toContain('portabel');
  });
});
