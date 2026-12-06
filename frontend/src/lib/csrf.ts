/** Reads the session-bound CSRF token the backend sets as a readable cookie. */
export const CSRF_COOKIE = 'maasaathi_csrf';
const UNSAFE = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
let inMemoryToken = '';

export function readCookie(cookieString: string, name: string): string {
  for (const part of cookieString.split(';')) {
    const [key, ...rest] = part.trim().split('=');
    if (key === name) return decodeURIComponent(rest.join('='));
  }
  return '';
}

export function csrfHeaders(method: string | undefined, cookieString: string): Record<string, string> {
  if (!UNSAFE.has((method ?? 'GET').toUpperCase())) return {};
  const token = readCookie(cookieString, CSRF_COOKIE) || inMemoryToken;
  return token ? { 'X-CSRF-Token': token } : {};
}

export function rememberCsrfToken(token: unknown): void {
  if (typeof token === 'string' && token) inMemoryToken = token;
}
