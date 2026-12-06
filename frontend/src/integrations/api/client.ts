import type { ApiEnvelope, MotherProfile, ReportRecord, TimelineItem, CallSession, HandoffCase } from './contracts';

export const runtimeConfig = {
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL || '',
  wsBaseUrl: import.meta.env.VITE_WS_BASE_URL || '',
};

export class ApiClient {
  constructor(private readonly baseUrl = runtimeConfig.apiBaseUrl) {}

  private async request<T>(path: string, init?: RequestInit): Promise<ApiEnvelope<T>> {
    if (!this.baseUrl) return { status: 'unavailable', error: { code: 'BACKEND_NOT_CONFIGURED', message: 'The service connection is not configured.', retryable: false } };
    try {
      const response = await fetch(`${this.baseUrl}${path}`, { ...init, credentials: 'include', headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } });
      const payload = await response.json() as ApiEnvelope<T>;
      return payload;
    } catch {
      return { status: navigator.onLine ? 'timeout' : 'offline', error: { code: navigator.onLine ? 'REQUEST_TIMEOUT' : 'OFFLINE', message: navigator.onLine ? 'The service did not respond.' : 'You appear to be offline.', retryable: true } };
    }
  }

  getMotherProfile() { return this.request<MotherProfile>('/api/mothers/profile'); }
  listReports() { return this.request<ReportRecord[]>('/api/records'); }
  listRecoveryTimeline() { return this.request<TimelineItem[]>('/api/recovery/timeline'); }
  createCallSession(body: { language: 'en' | 'kn'; captions: boolean }) { return this.request<CallSession>('/api/calls', { method: 'POST', body: JSON.stringify(body) }); }
  listHandoffs() { return this.request<HandoffCase[]>('/api/handoffs'); }
}

export const apiClient = new ApiClient();
