/** Markdown report rendering with DOMPurify sanitization and badge decoration. */

import DOMPurify from 'dompurify';
import { marked } from 'marked';

export type RiskTone = 'danger' | 'warning' | 'info' | 'success';

export interface RiskInfo {
  level: 'high' | 'medium' | 'low' | 'none';
  label: string;
  tone: RiskTone;
}

const RISK_MAP: Record<RiskInfo['level'], { label: string; tone: RiskTone }> = {
  high: { label: '风险：高', tone: 'danger' },
  medium: { label: '风险：中', tone: 'warning' },
  low: { label: '风险：低', tone: 'info' },
  none: { label: '风险：无', tone: 'success' },
};

/**
 * Renders Markdown to sanitized HTML.
 *
 * Args:
 *   markdown: Raw report Markdown.
 *
 * Returns:
 *   Sanitized HTML string safe to assign to innerHTML.
 */
export function renderReport(markdown: string): string {
  const rawHtml = marked.parse(markdown, {
    gfm: true,
    breaks: false,
    async: false,
  }) as string;
  return DOMPurify.sanitize(rawHtml, { USE_PROFILES: { html: true } });
}

/**
 * Decorates sanitized report DOM: severity badges on h3 prefixes and code
 * blocks.
 *
 * Args:
 *   root: Container element holding the rendered report.
 */
export function decorateReport(root: HTMLElement): void {
  const headings = root.querySelectorAll('h3');
  for (const heading of headings) {
    const text = heading.textContent ?? '';
    const match = /^\s*\[(critical|major|minor)\]\s*/i.exec(text);
    if (match === null) {
      continue;
    }
    stripLeadingText(heading, match[0].length);
    const badge = document.createElement('span');
    const level = match[1].toLowerCase();
    badge.className = `badge badge--${level}`;
    badge.textContent = level;
    heading.insertBefore(badge, heading.firstChild);
  }
}

function stripLeadingText(element: Element, count: number): void {
  let remaining = count;
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  const textNodes: Text[] = [];
  while (walker.nextNode()) {
    textNodes.push(walker.currentNode as Text);
  }
  for (const node of textNodes) {
    if (remaining <= 0) {
      break;
    }
    const data = node.data;
    const cut = Math.min(remaining, data.length);
    node.data = data.slice(cut);
    remaining -= cut;
  }
}

/**
 * Extracts the risk level from the report Markdown.
 *
 * Args:
 *   markdown: Raw report Markdown.
 *
 * Returns:
 *   Risk info, or null when no risk_level line is present.
 */
export function extractRisk(markdown: string): RiskInfo | null {
  const match =
    /risk_level[）)]*\**\s*[：:]\s*(high|medium|low|none)/i.exec(markdown);
  if (match === null) {
    return null;
  }
  const level = match[1].toLowerCase() as RiskInfo['level'];
  const entry = RISK_MAP[level];
  return { level, label: entry.label, tone: entry.tone };
}
