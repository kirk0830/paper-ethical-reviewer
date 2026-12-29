/** Shared UI helpers: toast notifications and modal focus management. */

export type ToastTone = 'success' | 'error' | 'info';

/**
 * Shows a transient toast message for 3 seconds.
 *
 * Args:
 *   message: Text to display.
 *   tone: Visual tone.
 */
export function showToast(message: string, tone: ToastTone = 'success'): void {
  let region = document.getElementById('toast-region');
  if (region === null) {
    region = document.createElement('div');
    region.id = 'toast-region';
    region.className = 'toast-region';
    region.setAttribute('role', 'status');
    region.setAttribute('aria-live', 'polite');
    document.body.appendChild(region);
  }
  const toast = document.createElement('div');
  toast.className = `toast toast--${tone}`;
  toast.textContent = message;
  region.appendChild(toast);
  window.setTimeout(() => {
    toast.remove();
  }, 3000);
}

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

/**
 * Returns focusable elements inside a container in DOM order.
 *
 * Args:
 *   container: Root element of the modal.
 *
 * Returns:
 *   Visible focusable elements.
 */
export function getFocusable(container: HTMLElement): HTMLElement[] {
  return Array.from(
    container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
  ).filter(
    (element) =>
      !element.hasAttribute('hidden') && element.getClientRects().length > 0,
  );
}

/**
 * Keeps Tab / Shift+Tab cycling inside a container.
 *
 * Args:
 *   container: Root element of the modal.
 *   event: Keyboard event to handle.
 */
export function trapFocus(container: HTMLElement, event: KeyboardEvent): void {
  if (event.key !== 'Tab') {
    return;
  }
  const focusable = getFocusable(container);
  if (focusable.length === 0) {
    event.preventDefault();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (event.shiftKey) {
    if (active === first || !container.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (active === last || !container.contains(active)) {
    event.preventDefault();
    first.focus();
  }
}
