import { describe, expect, it } from 'vitest';
import { csrfHeaders, readCookie, rememberCsrfToken } from './csrf';

describe('csrf helpers', () => {
  it('reads a named cookie among others', () => {
    expect(readCookie('a=1; maasaathi_csrf=abc%3D; b=2', 'maasaathi_csrf')).toBe('abc=');
    expect(readCookie('a=1', 'maasaathi_csrf')).toBe('');
  });
  it('adds the header only for unsafe methods with a token', () => {
    expect(csrfHeaders('GET', 'maasaathi_csrf=t')).toEqual({});
    expect(csrfHeaders('post', 'maasaathi_csrf=t')).toEqual({ 'X-CSRF-Token': 't' });
    expect(csrfHeaders('PATCH', '')).toEqual({});
  });
  it('can use the token returned by the signed-in user response', () => {
    rememberCsrfToken('memory-token');
    expect(csrfHeaders('POST', '')).toEqual({ 'X-CSRF-Token': 'memory-token' });
  });
});
