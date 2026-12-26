/* Orvima's own line icons. */
const P = {
  plus: `<path d="M12 5v14M5 12h14"/>`,
  find: `<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.500 4.500"/>`,
  menu: `<path d="M4 7h16M4 12h16M4 17h10"/>`,
  call: `<path d="M6.500 4h3l1.500 4-2 1.500a12 12 0 0 0 5.500 5.500l1.500-2 4 1.500v3a2 2 0 0 1-2.200 2A16.500 16.500 0 0 1 4.500 6.200 2 2 0 0 1 6.500 4z"/>`,
  side: `<rect x="3.500" y="4.500" width="17" height="15" rx="3"/><path d="M14.500 5v14"/>`,
  rail: `<rect x="3.500" y="4.500" width="17" height="15" rx="3"/><path d="M9.500 5v14"/>`,
  x: `<path d="m6 6 12 12M18 6 6 18"/>`,
  down: `<path d="m7 10 5 5 5-5"/>`,
  tick: `<path d="m5 12.500 4.500 4.500L19 7.500"/>`,
  up: `<path d="M12 19V5M6 11l6-6 6 6"/>`,
  mic: `<rect x="9" y="3.500" width="6" height="11" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>`,
  bin: `<path d="M5 7h14M10 7V4.500h4V7M7 7l1 12.500h8L17 7"/>`,
  chat: `<path d="M4 5h16v11h-9l-4.500 4v-4H4z"/>`,
  device: `<rect x="2.500" y="4" width="14" height="10" rx="1.500"/><path d="M6 18h7"/><rect x="15.500" y="9" width="6" height="11" rx="1.800" fill="var(--card)"/>`,
  cube: `<path d="m12 3 8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9"/>`,
  image: `<rect x="3" y="4.500" width="18" height="15" rx="2.500"/><circle cx="8.500" cy="9.500" r="1.800"/><path d="m3.500 17 5.500-4.500 4 3.500 3.500-3 4 3.500"/>`,
  wave: `<path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 10.500v3"/>`,
  pc: `<rect x="3" y="4.500" width="18" height="12.500" rx="2"/><path d="M8.500 20.500h7"/>`,
  phone: `<rect x="7" y="3" width="10" height="18" rx="2.500"/><path d="M11 18h2"/>`,
  gear: `<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>`,
  auto: `<path d="M12 3.500l1.900 5.100 5.100 1.900-5.100 1.900L12 17.500l-1.900-5.100L5 10.500l5.100-1.900z"/>`,
  lock: `<rect x="5" y="11" width="14" height="9" rx="2.500"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>`,
  code: `<path d="M8.500 7l-5 5 5 5M15.500 7l5 5-5 5"/>`,
  key: `<circle cx="8" cy="15.500" r="4"/><path d="M11 12.500L19.500 4M16 7.500l3 3"/>`,
  file: `<path d="M7 3.500h7l4 4v13H7zM14 3.500v4h4"/>`,
  end: `<path d="M3.500 14c5-5 12-5 17 0l-2 3-4-1.500V13a9 9 0 0 0-5 0v2.500L5.500 17z"/>`,
  web: `<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c4 3 4 14 0 17M12 3.500c-4 3-4 14 0 17"/>`,
  again: `<path d="M19.500 12a7.500 7.500 0 1 1-2.300-5.400M19.500 4v4h-4"/>`,
  stop: `<rect x="6.500" y="6.500" width="11" height="11" rx="2" fill="currentColor"/>`,
  home: `<path d="m4 11 8-7 8 7v8.500h-5.500V14h-5v5.500H4z"/>`,
};
export type IconName = keyof typeof P;

export function Icon({ n, className }: { n: IconName; className?: string }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true" className={className} dangerouslySetInnerHTML={{ __html: P[n] }} />;
}

export function Ring() {
  return (
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <path d="M56.9 29.82A25 25 0 1 1 34.18 7.1" stroke="currentColor" strokeWidth="10.3" strokeLinecap="round" fill="none" />
      <circle cx="49.68" cy="14.32" r="7.7" fill="#ff7440" />
    </svg>
  );
}
