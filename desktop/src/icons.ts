/** Inline SVG icon set (stroke 1.5-1.75, 16-20px, currentColor). */

export type IconName =
  | 'brand'
  | 'gear'
  | 'sun'
  | 'moon'
  | 'file'
  | 'folder'
  | 'play'
  | 'scan'
  | 'stop'
  | 'eye'
  | 'eyeOff'
  | 'plus'
  | 'x'
  | 'copy'
  | 'check'
  | 'alert'
  | 'doc'
  | 'terminal'
  | 'ban'
  | 'minus'
  | 'spinner'
  | 'pencil'
  | 'trash'
  | 'sliders'
  | 'chevron'
  | 'book';

const ICON_PATHS: Record<IconName, string> = {
  brand:
    '<path d="M12 3l7 2.8V11c0 4.6-2.9 7.8-7 9.4-4.1-1.6-7-4.8-7-9.4V5.8L12 3z"/>' +
    '<path d="M9 12l2 2 4-4"/>',
  gear:
    '<circle cx="12" cy="12" r="3"/>' +
    '<path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1' +
    'a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1' +
    'a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8' +
    'l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1' +
    'a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8' +
    'l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1' +
    'a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8' +
    'l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4' +
    'h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  sun:
    '<circle cx="12" cy="12" r="4"/>' +
    '<path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4' +
    'M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  file:
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>' +
    '<path d="M14 2v6h6"/>',
  folder:
    '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9' +
    'a2 2 0 0 1 2 2z"/>',
  play: '<path d="M7 4l13 8-13 8V4z"/>',
  scan:
    '<path d="M4 7V4h3M20 7V4h-3M4 17v3h3M20 17v3h-3' +
    'M7 9h10M7 12h10M7 15h6"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  eye:
    '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/>' +
    '<circle cx="12" cy="12" r="3"/>',
  eyeOff:
    '<path d="M2 12s3.5-7 10-7c1.7 0 3.2.5 4.5 1.2' +
    'M22 12s-3.5 7-10 7c-1.7 0-3.2-.4-4.5-1.1"/>' +
    '<path d="M3 3l18 18M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  copy:
    '<rect x="9" y="9" width="11" height="11" rx="2"/>' +
    '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  check: '<path d="M5 12l5 5L20 7"/>',
  alert:
    '<path d="M10.3 3.9L2.3 17.4A2 2 0 0 0 4 20.4h16a2 2 0 0 0 1.7-3' +
    'L13.7 3.9a2 2 0 0 0-3.4 0z"/>' +
    '<path d="M12 9v4M12 17h.01"/>',
  doc:
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>' +
    '<path d="M14 2v6h6M8 13h8M8 17h5"/>',
  terminal: '<path d="M4 17l6-5-6-5M12 19h8"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
  minus: '<path d="M5 12h14"/>',
  spinner: '<path d="M12 3a9 9 0 1 0 9 9"/>',
  pencil:
    '<path d="M12 20h9"/>' +
    '<path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/>',
  trash:
    '<path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2"/>' +
    '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>' +
    '<path d="M10 11v6M14 11v6"/>',
  sliders:
    '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3"/>' +
    '<path d="M1 14h6M9 8h6M17 16h6"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  book:
    '<path d="M2 4.5A2.5 2.5 0 0 1 4.5 2H20v18H4.5A2.5 2.5 0 0 1 2 17.5z"/>' +
    '<path d="M2 17.5A2.5 2.5 0 0 1 4.5 15H20M8 7h7M8 11h5"/>',
};

/**
 * Returns an inline SVG string for the requested icon.
 *
 * Args:
 *   name: Icon identifier.
 *   size: Rendered square size in CSS pixels.
 *   className: Optional extra CSS class on the svg element.
 *
 * Returns:
 *   Trusted static SVG markup string (never contains user data).
 */
export function icon(name: IconName, size = 16, className = ''): string {
  const cls = className.length > 0 ? ` class="${className}"` : '';
  return (
    `<svg${cls} width="${size}" height="${size}" viewBox="0 0 24 24" ` +
    'fill="none" stroke="currentColor" stroke-width="1.6" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ' +
    `focusable="false">${ICON_PATHS[name]}</svg>`
  );
}
