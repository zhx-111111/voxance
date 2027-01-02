import type { SVGProps } from 'react';

/** 统一规格：20×20 视图盒、1.6 线宽、round 端点，颜色跟 currentColor 走 */
type P = SVGProps<SVGSVGElement> & { size?: number };

const base = (size = 18): SVGProps<SVGSVGElement> => ({
  width: size,
  height: size,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.7,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
});

const mk = (d: React.ReactNode) =>
  function Icon({ size, ...rest }: P) {
    return (
      <svg {...base(size)} {...rest}>
        {d}
      </svg>
    );
  };

/* 指令页 / 侧边栏开关 */
export const IcCommand = mk(
  <>
    <path d="M8.5 3.5H7a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H10.5" />
    <path d="M12 3.5h1.5a3.5 3.5 0 0 1 0 7h-5" />
    <path d="M4 12h16" opacity="0.35" />
  </>,
);
export const IcMenu = mk(
  <>
    <path d="M4 7h16M4 12h16M4 17h16" />
  </>,
);
export const IcChevron = mk(
  <>
    <path d="m6 9.5 6 6 6-6" />
  </>,
);

/* 九个页签 */
export const IcSteps = mk(
  <>
    <path d="M4 7h6M4 12h9M4 17h5" />
    <path d="M16 6.5 19 9l-3 2.5" />
    <circle cx="19.5" cy="16.5" r="2.2" />
  </>,
);
export const IcPin = mk(
  <>
    <path d="M12 21s6-5.2 6-10a6 6 0 1 0-12 0c0 4.8 6 10 6 10Z" />
    <circle cx="12" cy="11" r="2.2" />
  </>,
);
export const IcApps = mk(
  <>
    <rect x="3.5" y="3.5" width="7" height="7" rx="2" />
    <rect x="13.5" y="3.5" width="7" height="7" rx="2" />
    <rect x="3.5" y="13.5" width="7" height="7" rx="2" />
    <path d="M14 17h6M17 14v6" />
  </>,
);
export const IcSpell = mk(
  <>
    <path d="M4 19 9.5 5l5.5 14" />
    <path d="M6.2 14.5h6.6" />
    <path d="M18 13v6M15 16h6" />
  </>,
);
export const IcFlame = mk(
  <>
    <path d="M12 3.5c3.2 3 5.5 5.4 5.5 9a5.5 5.5 0 1 1-11 0c0-2 .9-3.6 2.2-5.2.9 1.1 1.6 1.8 2.6 2.3.1-2.1.4-4.2.7-6.1Z" />
  </>,
);
export const IcFinger = mk(
  <>
    <path d="M12 4.5a6.5 6.5 0 0 1 6.5 6.5v2.2" />
    <path d="M12 8a3 3 0 0 1 3 3v3.4a6 6 0 0 1-.7 2.8" />
    <path d="M9 11a3 3 0 0 1 1-2.2" />
    <path d="M9 11v4.2c0 1.3-.3 2.6-.9 3.8" />
    <path d="M5.7 15.8c.2-1.2.3-2.4.3-3.6A6 6 0 0 1 7 8" />
    <path d="M12 11v5.5c0 1-.2 2-.6 2.9" />
  </>,
);
export const IcSpeaker = mk(
  <>
    <path d="M4.5 9.5h2.8L12 5.8v12.4L7.3 14.5H4.5a1 1 0 0 1-1-1v-3a1 1 0 0 1 1-1Z" />
    <path d="M15.5 9a4 4 0 0 1 0 6" />
    <path d="M18 6.8a7.5 7.5 0 0 1 0 10.4" />
  </>,
);
export const IcChip = mk(
  <>
    <rect x="6.5" y="6.5" width="11" height="11" rx="2.6" />
    <path d="M10 3.5v3M14 3.5v3M10 17.5v3M14 17.5v3M3.5 10h3M3.5 14h3M17.5 10h3M17.5 14h3" />
    <rect x="10" y="10" width="4" height="4" rx="1" />
  </>,
);
export const IcSwap = mk(
  <>
    <path d="M4 8h13l-3-3" />
    <path d="M20 16H7l3 3" />
  </>,
);

/* 动作与状态 */
export const IcLock = mk(
  <>
    <rect x="4.5" y="10.5" width="15" height="10" rx="3" />
    <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" />
    <circle cx="12" cy="15.5" r="1.3" />
  </>,
);
export const IcLogout = mk(
  <>
    <path d="M14 5H7a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h7" />
    <path d="M17 8.5 20.5 12 17 15.5M10.5 12h9.5" />
  </>,
);
export const IcSun = mk(
  <>
    <circle cx="12" cy="12" r="4.2" />
    <path d="M12 2.8v2.4M12 18.8v2.4M4.6 12H2.2M21.8 12h-2.4M5.9 5.9 7.6 7.6M16.4 16.4l1.7 1.7M18.1 5.9l-1.7 1.7M7.6 16.4l-1.7 1.7" />
  </>,
);
export const IcMoon = mk(<path d="M20 14.2A8.2 8.2 0 0 1 9.8 4a8.4 8.4 0 1 0 10.2 10.2Z" />);
export const IcAuto = mk(
  <>
    <path d="M3 12a9 9 0 0 1 15.3-6.4L21 8" />
    <path d="M21 4v4h-4" />
    <path d="M21 12a9 9 0 0 1-15.3 6.4L3 16" />
    <path d="M3 20v-4h4" />
  </>,
);
export const IcPlus = mk(<path d="M12 5v14M5 12h14" />);
export const IcTrash = mk(
  <>
    <path d="M4.5 7h15M9.5 7V5.2A1.2 1.2 0 0 1 10.7 4h2.6a1.2 1.2 0 0 1 1.2 1.2V7" />
    <path d="M6.5 7l.8 11.2A2 2 0 0 0 9.3 20h5.4a2 2 0 0 0 2-1.8L17.5 7" />
    <path d="M10.5 11v5M13.5 11v5" />
  </>,
);
export const IcEye = mk(
  <>
    <path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12S18 18.2 12 18.2 2.5 12 2.5 12Z" />
    <circle cx="12" cy="12" r="2.7" />
  </>,
);
export const IcEyeOff = mk(
  <>
    <path d="M4 4l16 16" />
    <path d="M9.9 6.3A9.6 9.6 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-2.7 3.4" />
    <path d="M6.6 7.9A16.6 16.6 0 0 0 2.5 12S6 18 12 18a9.4 9.4 0 0 0 3.4-.6" />
    <path d="M10 10.2a2.7 2.7 0 0 0 3.8 3.8" />
  </>,
);
export const IcCopy = mk(
  <>
    <rect x="9" y="9" width="11" height="11" rx="2.4" />
    <path d="M15 6.5A2.5 2.5 0 0 0 12.5 4H6.5A2.5 2.5 0 0 0 4 6.5v6A2.5 2.5 0 0 0 6.5 15" />
  </>,
);
export const IcCheck = mk(<path d="M4.5 12.5 9.5 17.5 19.5 6.5" />);
export const IcUp = mk(<path d="M12 19V5M6 11l6-6 6 6" />);
export const IcDown = mk(<path d="M12 5v14M6 13l6 6 6-6" />);
export const IcSpark = mk(
  <>
    <path d="M12 3.5l1.9 4.9 4.9 1.9-4.9 1.9L12 17.1l-1.9-4.9-4.9-1.9 4.9-1.9Z" />
    <path d="M18.5 16.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8Z" />
  </>,
);
export const IcMic = mk(
  <>
    <rect x="9" y="3.2" width="6" height="10.4" rx="3" />
    <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v2.8M8.6 20.8h6.8" />
  </>,
);
export const IcCloud = mk(
  <>
    <path d="M7 18.5h9.5a3.5 3.5 0 0 0 .4-7 5 5 0 0 0-9.6-1.3A4.2 4.2 0 0 0 7 18.5Z" />
  </>,
);

export const IcShield = mk(
  <>
    <path d="M12 3 4.5 6v5.5c0 4.6 3.2 7.8 7.5 9.5 4.3-1.7 7.5-4.9 7.5-9.5V6L12 3Z" />
    <path d="m8.5 12 2.2 2.2 4.8-5" />
  </>,
);
