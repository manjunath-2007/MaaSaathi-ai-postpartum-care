import { describe, expect, it } from 'vitest';
import { isMotherRoute, normalizePath } from './route';

describe('route helpers', () => {
  it('normalizes trailing slashes without changing the home route', () => {
    expect(normalizePath('/mother/home/')).toBe('/mother/home');
    expect(normalizePath('/')).toBe('/');
  });

  it('recognizes mother workspace routes', () => {
    expect(isMotherRoute('/mother/reports')).toBe(true);
    expect(isMotherRoute('/care-team')).toBe(false);
  });
});
