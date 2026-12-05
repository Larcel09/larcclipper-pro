import { useId } from 'react';
import { useStudioStore } from '@/store/useStudioStore';
import type { ThemeId } from '@/types/domain';

interface BrandMarkProps {
  size?: number;
  tile?: boolean;
}

const PALETTES: Record<
  ThemeId,
  { a1: string; a2: string; darkTop: string; darkBot: string; lightTop: string; lightBot: string }
> = {
  graphite: { a1: '#6D4AFF', a2: '#A291FF', darkTop: '#242732', darkBot: '#14161C', lightTop: '#FFFFFF', lightBot: '#EFF1F7' },
  crimson:  { a1: '#D34033', a2: '#F27A6B', darkTop: '#27292E', darkBot: '#17181B', lightTop: '#FFFFFF', lightBot: '#F4EFED' },
  neon:     { a1: '#D91E63', a2: '#FF7A18', darkTop: '#201C2C', darkBot: '#12101A', lightTop: '#FFFFFF', lightBot: '#FCEFE9' },
  lightpro: { a1: '#1D4ED8', a2: '#60A5FA', darkTop: '#1E283D', darkBot: '#111827', lightTop: '#FFFFFF', lightBot: '#EDF2F8' }
};

/**
 * Viewfinder L · Play Prism — Pure geometric vector brand mark.
 * Automatically adapts to all 4 themes × Dark/Light with crisp retina clarity.
 */
export function BrandMark({ size = 26, tile = true }: BrandMarkProps) {
  const uid = useId().replace(/:/g, '');
  const theme = useStudioStore((s) => s.theme);
  const mode = useStudioStore((s) => s.mode);
  const p = PALETTES[theme] ?? PALETTES.graphite;
  const isLight = mode === 'light';

  const fg = isLight ? '#14171F' : '#FFFFFF';
  const bgTop = isLight ? p.lightTop : p.darkTop;
  const bgBot = isLight ? p.lightBot : p.darkBot;
  const stroke = isLight ? 'rgba(15,23,42,0.12)' : 'rgba(255,255,255,0.13)';

  return (
    <svg
      className="brand-mark-svg"
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      aria-hidden="true"
      xmlns="http://www.w3.org/2000/svg"
    >
      <defs>
        <linearGradient id={`${uid}_p`} x1="30" y1="17" x2="47" y2="36" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor={p.a2} />
          <stop offset="100%" stopColor={p.a1} />
        </linearGradient>
        {tile && (
          <linearGradient id={`${uid}_b`} x1="4" y1="2" x2="60" y2="62" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor={bgTop} />
            <stop offset="100%" stopColor={bgBot} />
          </linearGradient>
        )}
      </defs>
      {tile && (
        <rect
          x="1.5"
          y="1.5"
          width="61"
          height="61"
          rx="15.5"
          fill={`url(#${uid}_b)`}
          stroke={stroke}
          strokeWidth="1.6"
        />
      )}
      <path
        d="M17 19.5C17 17.84 18.34 16.5 20 16.5H21.5C23.16 16.5 24.5 17.84 24.5 19.5V37.5C24.5 38.88 25.62 40 27 40H44.5C46.16 40 47.5 41.34 47.5 43V44.5C47.5 46.16 46.16 47.5 44.5 47.5H23.5C19.91 47.5 17 44.59 17 41V19.5Z"
        fill={fg}
      />
      <path
        d="M30.5 19.6C30.5 17.92 32.34 16.9 33.77 17.78L45.38 24.92C46.74 25.76 46.74 27.74 45.38 28.58L33.77 35.72C32.34 36.6 30.5 35.58 30.5 33.9V19.6Z"
        fill={`url(#${uid}_p)`}
      />
    </svg>
  );
}
