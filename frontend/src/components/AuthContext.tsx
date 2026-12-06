import { createContext, useContext } from 'react';
import type { AuthUser } from '../integrations/api/services';

export type AuthState = { user: AuthUser | null; loading: boolean; error: string };
export const AuthContext = createContext<AuthState>({ user: null, loading: true, error: '' });
export const useAuth = () => useContext(AuthContext);
