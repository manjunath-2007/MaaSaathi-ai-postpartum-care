export function normalizePath(pathname: string): string {
  if (!pathname || pathname === '/') return '/';
  return pathname.replace(/\/+$/, '') || '/';
}

export function isMotherRoute(pathname: string): boolean {
  return normalizePath(pathname).startsWith('/mother/');
}

export function isWorkerRoute(pathname: string): boolean {
  return normalizePath(pathname).startsWith('/worker');
}

export function isCareRoute(pathname: string): boolean {
  return normalizePath(pathname).startsWith('/care-team');
}
