/** Real FastAPI contracts. Do not convert an HTTP error into a successful action. */
import { csrfHeaders, rememberCsrfToken } from '../../lib/csrf';
const base = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

export type LanguageCode = 'en-IN' | 'kn-IN';
export type SafetyOutcome = 'CONTINUE' | 'CLARIFY' | 'ABSTAIN_AND_REFER' | 'URGENT_ESCALATION';
export type VoiceSession = { session_id: string; mother_id: string; language: LanguageCode; greeting: string };
export type HandoffContact = {
  staff_account_id: string;
  name: string;
  role: string;
  phone: string;
  availability_status: string;
  verified_role: boolean;
  referral_consent: boolean;
};
export type HandoffInfo = {
  case_id: string;
  reason: string;
  priority: string;
  explanation: string;
  primary_contact: HandoffContact | null;
  secondary_contact: HandoffContact | null;
  tele_manas_number: string | null;
  emergency_number: string;
};
export type VoiceTurn = {
  reply: string; decision: SafetyOutcome; decision_detail: {
    reason_code?: string; priority?: string; llm_status?: string; llm_status_message?: string;
    handoff_required?: boolean;
  }; case_id: string | null; handoff?: HandoffInfo | null; disclaimer: string;
  latency?: {
    safety_ms: number;
    llm_ms?: number;
    llm_total_ms?: number;
    total_turn_ms: number;
    llm_ttft_ms?: number;
    first_sentence_ms?: number;
  };
};
export type VoiceMessage = { role: 'mother' | 'assistant'; text: string; created_at: string };
export type VoiceCase = { id: string; session_id: string; mother_id: string; priority: 'urgent' | 'routine'; reason: string; summary: string; status: string; assigned_role: string; created_at: string; updated_at: string };
export type CaseAudit = { action: string; actor: string; detail: string; created_at: string };
export type MotherProfile = {
  id: string; name: string; age: number | null; preferredLanguage: 'en' | 'kn'; deliveryDate?: string; contactMethod: string;
  phone?: string; altPhone?: string; contactOwnership?: string; preferredContactTime?: string; phoneVerificationStatus?: string; locality?: string;
  consent: { storeReports: boolean; aiContact: boolean; professionalSharing: boolean; followupContact?: boolean }; demo_only: false;
};
export type EligibleWorker = { id: string; name: string; role: StaffRole; locality: string; availability_status: string; work_phone: string | null; is_assigned_to_me?: boolean };
export type WorkerPatient = {
  id: string; full_name: string; age: number | null; preferred_language: 'en' | 'kn'; contact_method: string;
  contact_phone: string; alt_phone?: string; contact_ownership?: string; contact_person_name?: string;
  contact_person_relationship?: string; contact_person_purpose?: string; preferred_contact_time?: string;
  phone_verification_status?: string; locality?: string; followup_method: string; claimed: boolean;
  assigned_worker?: { staff_account_id?: string; email?: string; role?: string } | null;
};
export type RecoveryEvent = { id: string; occurredAt: string; label: string; source: string; status: string; detail?: string };
export type CheckinRecord = { id: string; scheduledFor: string; language: 'en' | 'kn'; status: string; demo_only: false };
export type Health = { status: string; demo_only: boolean; data_mode?: 'demo' | 'real'; llm_configured: boolean; llm_live_verified: boolean; browser_speech_support: string };
export type Capabilities = { data_mode: 'real'; ollama_model: string; ollama_available: boolean; sarvam_configured: boolean; report_encryption_configured: boolean };
export type StaffRole = 'health_worker' | 'clinician' | 'lactation_professional' | 'care_coordinator' | 'admin' | 'auditor';
export type StaffStatus = 'invited' | 'pending_review' | 'approved' | 'suspended' | 'revoked';
export type AuthUser = {
  id: string; email: string; name: string;
  role: 'mother' | 'worker' | 'clinician' | 'admin' | 'auditor' | 'staff_pending';
  account_type: 'mother' | 'staff'; staff_role: StaffRole | null; staff_status: StaffStatus | null;
  identity_assurance_required: boolean; permissions: string[]; data_mode: 'demo' | 'real'; csrf_token?: string;
};
export type ReportCategory = 'discharge_summary' | 'prescription' | 'lab_or_scan' | 'vaccination_or_appointment' | 'lactation_or_postpartum' | 'other';
export type ReportStatus = 'UPLOADING' | 'PROCESSING' | 'READY' | 'QUARANTINED' | 'FAILED' | 'DELETED';
export type ReportShare = { id: string; scope: string; caseId: string | null; grantedAt: string; caseStatus: string | null; reviewStatus: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED'; reviewStartedAt: string | null; reviewCompletedAt: string | null };
export type Report = { id: string; filename: string; category: ReportCategory; mimeType: string; sizeBytes: number; status: ReportStatus; statusMessage: string; scanStatus: string; ocrStatus: string; aiSummaryStatus: string; sharingState: 'PRIVATE' | 'SHARED'; uploadedAt: string; processedAt: string | null; retentionUntil: string | null; isSynthetic: boolean; contentStored: boolean; downloadable: boolean; shares: ReportShare[]; note?: string };
export type ReportSummary = { label: 'AI_GENERATED_NOT_A_DIAGNOSIS'; disclaimer: string; text: string; createdAt: string; needsHumanReview: boolean; guidance: string | null };
export type StaffReport = { id: string; category: ReportCategory; mimeType: string; sizeBytes: number; status: ReportStatus; aiSummaryStatus: string; uploadedAt: string; isSynthetic: boolean; downloadable: boolean; reviewStatus: 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED'; reviewStartedAt: string | null; reviewCompletedAt: string | null };
export type ConsentType = 'ai_support' | 'report_storage' | 'report_ai_processing' | 'human_report_review' | 'voice_call' | 'outbound_call' | 'call_recording' | 'call_transcript_storage' | 'sms_notification' | 'whatsapp_notification' | 'email_notification' | 'data_storage_retention';
export type ConsentState = { granted: boolean; version: string | null; updated_at: string | null; needs_renewal: boolean };
export type Consents = { version: string; current: Record<ConsentType, ConsentState>; history: { consent_type: ConsentType; granted: boolean; consent_version: string; source: string; created_at: string }[] };
export type DataRequest = { id: string; request_type: 'export' | 'deletion'; status: string; created_at: string; completed_at: string | null };
export type CaseDetail = VoiceCase & { version: number; is_synthetic: boolean; allowed_transitions: string[] };
export type StaffApplication = { id: string; full_name: string; email: string; requested_role: StaffRole; organization: string; service_area: string; registration_body: string; registration_number: string; availability: string; status: 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED'; decision_reason: string | null; decided_at: string | null; created_at: string; is_synthetic: boolean };
export type StaffAccount = { id: string; email: string; role: StaffRole; status: StaffStatus; created_via: string; linked: boolean; status_reason: string | null; approved_at: string | null; created_at: string; updated_at: string; is_synthetic: boolean };
export type AuditRow = { id: number; occurred_at: string; actor_user_id: string | null; actor_role: string | null; action: string; target_type: string | null; target_id: string | null; outcome: 'success' | 'denied' | 'failure'; detail: string };
export type Invitation = { invitation_id: string; staff_account_id: string; status: string; expires_at: string; accept_url: string };

export class ServiceError extends Error {
  constructor(public readonly status: number, message: string) { super(message); this.name = 'ServiceError'; }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  for (const [key, value] of Object.entries(csrfHeaders(options.method, document.cookie))) headers.set(key, value);
  if (!(options.body instanceof FormData) && options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  let response: Response;
  try { response = await fetch(`${base}${path}`, { ...options, headers, credentials: 'include' }); }
  catch { throw new ServiceError(0, 'Cannot reach the MaaSaathi backend. Check that FastAPI is running.'); }
  if (!response.ok) {
    // 502/504 from the dev proxy means the backend process is down or crashed at startup.
    let message = response.status === 502 || response.status === 504
      ? 'Cannot reach the MaaSaathi backend (it may have stopped or failed to start). Check the backend terminal for an error, then reload.'
      : `Request failed (HTTP ${response.status}).`;
    try {
      const payload = await response.json() as { detail?: string | Array<{ msg?: string }> };
      if (typeof payload.detail === 'string') message = payload.detail;
      else if (Array.isArray(payload.detail)) message = payload.detail.map(x => x.msg || 'Invalid value').join(', ');
    } catch { /* Response may be empty, HTML, or provider audio. */ }
    throw new ServiceError(response.status, message);
  }
  const payload = await response.json() as T;
  if (payload && typeof payload === 'object' && 'csrf_token' in payload) {
    rememberCsrfToken((payload as { csrf_token?: unknown }).csrf_token);
  }
  return payload;
}

const json = (body: unknown) => JSON.stringify(body);
export const services = {
  me: () => request<AuthUser>('/api/auth/me'),
  motherSignup: (name: string, email: string, password: string, remember_me = false) =>
    request<{ signed_in: boolean; needs_profile: boolean }>('/api/auth/mother/signup', { method: 'POST', body: json({ name, email, password, remember_me }) }),
  motherLogin: (email: string, password: string, remember_me = false) =>
    request<{ signed_in: boolean; needs_profile: boolean }>('/api/auth/mother/login', { method: 'POST', body: json({ email, password, remember_me }) }),
  staffLogin: (email: string, password: string, remember_me = false) => request<{ signed_in: boolean }>('/api/auth/staff/login', { method: 'POST', body: json({ email, password, remember_me }) }),
  logout: () => request<{ signed_out: boolean }>('/api/auth/logout', { method: 'POST' }),
  health: () => request<Health>('/api/health'),
  capabilities: () => request<Capabilities>('/api/capabilities'),
  startVoice: (language: LanguageCode) => request<VoiceSession>('/api/sessions', { method: 'POST', body: json({ language }) }),
  turn: (session_id: string, text: string, transcription_uncertain = false, signal?: AbortSignal) => request<VoiceTurn>('/api/turn', { method: 'POST', body: json({ session_id, text, transcription_uncertain }), signal }),
  async turnStream(
    session_id: string,
    text: string,
    onSentence: (sentence: string, index: number) => void,
    transcription_uncertain = false,
    signal?: AbortSignal,
  ): Promise<VoiceTurn> {
    const headers = new Headers({ 'Content-Type': 'application/json', ...csrfHeaders('POST', document.cookie) });
    let response: Response;
    try {
      response = await fetch(`${base}/api/turn/stream`, {
        method: 'POST',
        headers,
        credentials: 'include',
        body: json({ session_id, text, transcription_uncertain }),
        signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') throw err;
      throw new ServiceError(0, 'Cannot reach the MaaSaathi backend. Check that FastAPI is running.');
    }
    if (!response.ok || !response.body) {
      let message = `Request failed (HTTP ${response.status}).`;
      try {
        const payload = await response.json() as { detail?: string };
        if (typeof payload.detail === 'string') message = payload.detail;
      } catch { /* ignore */ }
      throw new ServiceError(response.status, message);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finalTurn: VoiceTurn | null = null;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        const ev = JSON.parse(trimmed) as
          | { type: 'sentence'; index: number; text: string }
          | ({ type: 'done' } & VoiceTurn);
        if (ev.type === 'sentence') {
          onSentence(ev.text, ev.index);
        } else if (ev.type === 'done') {
          finalTurn = ev;
        }
      }
    }
    if (!finalTurn) throw new ServiceError(502, 'Incomplete streaming response from MaaSaathi.');
    return finalTurn;
  },
  messages: (id: string) => request<VoiceMessage[]>(`/api/sessions/${encodeURIComponent(id)}/messages`),
  cases: () => request<VoiceCase[]>('/api/cases'),
  caseAudit: (id: string) => request<CaseAudit[]>(`/api/cases/${encodeURIComponent(id)}/audit`),
  updateCase: (id: string, status: string, detail = '') =>
    request<{ id: string; status: string; demo_only: boolean }>(`/api/cases/${encodeURIComponent(id)}`, {
      method: 'PATCH', body: json({ status, detail }),
    }),
  /** Sarvam TTS returns WAV bytes (not a JSON envelope). Original backend controls errors. */
  async tts(text: string, language_code: LanguageCode, signal?: AbortSignal) {
    let response: Response;
    try { response = await fetch(`${base}/api/tts`, { method: 'POST', headers: { 'Content-Type': 'application/json', ...csrfHeaders('POST', document.cookie) }, credentials: 'include', body: json({ text, language_code }), signal }); }
    catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') throw err;
      throw new ServiceError(0, 'Speech service unavailable. Text reply is still available.');
    }
    if (!response.ok) {
      let message = 'Voice output unavailable. You can still read the answer.';
      try { const payload = await response.json() as { detail?: string }; if (payload.detail) message = payload.detail; } catch { /* no-op */ }
      throw new ServiceError(response.status, message);
    }
    return response.blob();
  },
  async transcribeAudio(audio: Blob, language_code: LanguageCode, session_id: string) {
    const form = new FormData();
    const extension = audio.type.includes('ogg') ? 'ogg' : audio.type.includes('mp4') ? 'mp4' : 'webm';
    form.append('file', audio, `recording.${extension}`);
    form.append('language_code', language_code);
    form.append('session_id', session_id);
    let response: Response;
    try {
      response = await fetch(`${base}/api/stt`, {
        method: 'POST',
        headers: csrfHeaders('POST', document.cookie),
        credentials: 'include',
        body: form,
      });
    } catch {
      throw new ServiceError(0, 'Cannot reach speech transcription. Check that FastAPI is running.');
    }
    if (!response.ok) {
      let message = `Speech transcription failed (HTTP ${response.status}).`;
      try {
        const payload = await response.json() as { detail?: string };
        if (payload.detail) message = payload.detail;
      } catch { /* Response may be empty or non-JSON. */ }
      throw new ServiceError(response.status, message);
    }
    return await response.json() as { transcript: string; language_code: LanguageCode; stt_ms?: number };
  },
  profile: () => request<MotherProfile>('/api/mothers/profile'),
  saveProfile: (input: { name: string; age: number; preferred_language: 'en' | 'kn'; delivery_date: string; contact_method: string; phone?: string; alt_phone?: string; contact_ownership?: string; preferred_contact_time?: string; locality?: string; followup_consent?: boolean; ai_consent: boolean; report_consent: boolean; professional_consent: boolean; not_safe_to_talk_now: boolean }) =>
    request<MotherProfile>('/api/mothers/profile', { method: 'POST', body: json(input) }),
  eligibleWorkers: (search = '', locality = '') =>
    request<EligibleWorker[]>(`/api/workers/eligible?search=${encodeURIComponent(search)}&locality=${encodeURIComponent(locality)}`),
  motherAssignedWorker: () => request<{ assigned: EligibleWorker | null }>('/api/mothers/assigned-worker'),
  motherSelectWorker: (staff_account_id: string) =>
    request<{ status: string; patient_id: string; staff_account_id: string }>('/api/mothers/select-worker', { method: 'POST', body: json({ staff_account_id }) }),
  reportCaseCallOutcome: (caseId: string, input: { outcome: 'dialer_opened' | 'connected' | 'unanswered' | 'call_later' | 'callback_requested'; target?: 'primary' | 'secondary' | 'tele_manas' | 'emergency'; notes?: string }) =>
    request<{ case_id: string; outcome: string; status: string; case_remains_open: boolean; coordinator_queue_updated: boolean; primary_contact: HandoffContact | null; secondary_contact: HandoffContact | null; tele_manas_number: string; emergency_number: string }>(`/api/cases/${encodeURIComponent(caseId)}/call-outcome`, { method: 'POST', body: json(input) }),
  getHusbandContact: () => request<{ configured: boolean; contact: { id: string; husband_name: string; phone: string; preferred_language: 'en' | 'kn'; phone_verification_status: string; recipient_verified: boolean; sharing_enabled: boolean; withdrawn_at: string | null; latest_invitation: { id: string; status: string; expires_at: string; created_at: string } | null } | null }>('/api/family-support/contact'),
  saveHusbandContact: (input: { husband_name: string; phone: string; preferred_language: 'en' | 'kn' }) =>
    request<{ id: string; husband_name: string; phone: string; phone_verification_status: string; recipient_verified: boolean }>('/api/family-support/contact', { method: 'POST', body: json(input) }),
  createHusbandInvite: (expires_hours = 72) =>
    request<{ invitation_id: string; token: string; invite_path: string; expires_at: string; delivery_status: string; notice: string }>('/api/family-support/invite', { method: 'POST', body: json({ expires_hours }) }),
  acceptHusbandInvite: (input: { token: string; name: string; email: string; phone: string; password: string }) =>
    request<{ status: string; role: string; recipient_verified: boolean }>('/api/family-support/accept-invite', { method: 'POST', body: json(input) }),
  familySources: () => request<{ emotional_concerns: Array<{ id: string; concern_key: string; concern_label: string; status: string; updated_at: string }>; timeline_entries: RecoveryEvent[] }>('/api/family-support/sources'),
  familyShares: () => request<{ shares: Array<{ id: string; source_type: string; source_id: string | null; summary_text: string; language: 'en' | 'kn'; content_version: number; status: string; expires_at: string | null; approved_at: string | null; viewed_at: string | null; revoked_at: string | null; created_at: string }>; audit_history: Array<{ id: number; action: string; share_id: string | null; content_version: number; detail: string; created_at: string }> }>('/api/family-support/shares'),
  createShareDraft: (input: { source_type: string; source_id?: string | null; summary_text: string; language: 'en' | 'kn'; generate_ai_summary: boolean; expires_hours?: number | null }) =>
    request<{ id: string; status: string; content_version: number; summary_text: string; expires_at: string | null }>('/api/family-support/shares/draft', { method: 'POST', body: json(input) }),
  editShareContent: (shareId: string, summary_text: string, expires_hours?: number | null) =>
    request<{ id: string; status: string; content_version: number; summary_text: string; requires_reapproval: boolean }>(`/api/family-support/shares/${encodeURIComponent(shareId)}`, { method: 'PATCH', body: json({ summary_text, expires_hours }) }),
  approveShare: (shareId: string, recipient_confirmed: boolean, explicit_authorization: boolean, expires_hours?: number | null) =>
    request<{ id: string; status: string; content_version: number; expires_at: string | null }>(`/api/family-support/shares/${encodeURIComponent(shareId)}/approve`, { method: 'POST', body: json({ recipient_confirmed, explicit_authorization, expires_hours }) }),
  revokeShare: (shareId: string) =>
    request<{ id: string; status: string; notice: string }>(`/api/family-support/shares/${encodeURIComponent(shareId)}/revoke`, { method: 'POST' }),
  withdrawHusbandSharing: () =>
    request<{ withdrawn: boolean; sessions_revoked: number; notice: string }>('/api/family-support/withdraw', { method: 'POST' }),
  husbandPortal: () =>
    request<{ recipient_name: string; language: 'en' | 'kn'; shared_items: Array<{ id: string; summary_text: string; language: string; approved_at: string | null; expires_at: string | null; status: string }>; practical_suggestions: string[]; disclaimer: string }>('/api/family-support/portal'),
  wellnessVideos: (category = '', language = '') =>
    request<{ videos: Array<{ id: string; video_id: string; url: string; thumbnail_url: string; title: string; publisher: string; duration: string; language: string; category: string; description: string; recovery_suitability: string; restrictions: string; safety_guidance: string; suitability_note: string; clearance_required: boolean; source_verified_at: string; clinical_review_status: string }>; recovery_context: { days_postpartum: number | null; has_csection_record: boolean; active_symptom_caution: boolean; medical_clearance_required: boolean } }>(`/api/wellness/videos?category=${encodeURIComponent(category)}&language=${encodeURIComponent(language)}`),
  workerPatients: (search = '') => request<WorkerPatient[]>(`/api/worker/patients?search=${encodeURIComponent(search)}`),
  workerRegisterPatient: (input: { full_name: string; age?: number; preferred_language: 'en' | 'kn'; contact_method: string; contact_phone?: string; alt_phone?: string; contact_ownership?: string; contact_person_name?: string; contact_person_relationship?: string; contact_person_purpose?: string; preferred_contact_time?: string; locality?: string; delivery_date?: string; consent_granted: boolean; consent_basis?: string; followup_method?: string }) =>
    request<{ id: string; full_name: string; claim_token: string; followup_method: string }>('/api/worker/patients', { method: 'POST', body: json(input) }),
  workerAssignPatient: (patientId: string, staff_account_id: string) =>
    request<{ status: string; patient_id: string; staff_account_id: string }>(`/api/worker/patients/${encodeURIComponent(patientId)}/assign`, { method: 'POST', body: json({ staff_account_id }) }),
  workerStartAssistedSession: (patientId: string, input: { language: 'en-IN' | 'kn-IN'; maternal_consent_confirmed: boolean; maternal_identity_confirmed: boolean }) =>
    request<{ session_id: string; patient_id: string; patient_name: string; language: LanguageCode; greeting: string; assisted_session: boolean }>(`/api/worker/patients/${encodeURIComponent(patientId)}/assisted-sessions`, { method: 'POST', body: json(input) }),
  workerPatientTimeline: (patientId: string) =>
    request<RecoveryEvent[]>(`/api/worker/patients/${encodeURIComponent(patientId)}/timeline`),
  workerPatientReports: (patientId: string) =>
    request<Report[]>(`/api/worker/patients/${encodeURIComponent(patientId)}/reports`),
  workerUploadReport: (patientId: string, file: File, category: ReportCategory, inPersonConfirmation = true) => {
    const form = new FormData();
    form.append('file', file);
    form.append('category', category);
    form.append('in_person_confirmation', String(inPersonConfirmation));
    return request<Report>(`/api/worker/patients/${encodeURIComponent(patientId)}/reports`, { method: 'POST', body: form });
  },
  staffMyContact: () => request<{ staff_account_id: string; email: string; role: StaffRole; full_name: string; locality: string; availability_status: string; work_phone: string }>('/api/staff/me/contact'),
  staffUpdateMyContact: (input: { full_name: string; locality: string; availability_status: string; work_phone: string }) =>
    request<{ status: string }>('/api/staff/me/contact', { method: 'PUT', body: json(input) }),
  timeline: () => request<RecoveryEvent[]>('/api/recovery/timeline'),
  scheduleCheckin: (scheduled_for: string, language: 'en' | 'kn') =>
    request<CheckinRecord>('/api/calls/schedule', { method: 'POST', body: json({ scheduled_for, language }) }),
  checkins: () => request<CheckinRecord[]>('/api/calls/schedule'),
  scheduleSixMonths: (language: 'en' | 'kn', preferred_hour = 10, frequency: 'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly' = 'standard') =>
    request<{ scheduled: Array<{ id: string; scheduledFor: string; channel: string; milestoneDay: number }>; channel: string; frequency: string }>('/api/calls/schedule-six-months', { method: 'POST', body: json({ language, preferred_hour, frequency }) }),
  dueBrowserCalls: () => request<Array<{ id: string; scheduledFor: string; language: 'en' | 'kn'; status: string; channel: string; notes: string; isDue: boolean; isOverdue?: boolean }>>('/api/browser-calls/due'),
  browserCallState: (checkinId: string, state: 'invitation_accepted' | 'consent_confirmed' | 'conversation_started' | 'interrupted', session_id?: string) =>
    request<{ id: string; status: string; outcome: string }>(`/api/browser-calls/${encodeURIComponent(checkinId)}/state`, { method: 'POST', body: json({ state, session_id }) }),
  completeBrowserCall: (checkinId: string, session_id?: string, notes = '') =>
    request<{ id: string; status: string; outcome?: string }>(`/api/browser-calls/${encodeURIComponent(checkinId)}/complete`, { method: 'POST', body: json({ session_id, notes }) }),
  workerScheduleSixMonths: (patientId: string, language: 'en' | 'kn', preferred_hour = 10, frequency: 'standard' | 'daily' | 'every_2_days' | 'every_3_days' | 'weekly' | 'biweekly' | 'monthly' = 'standard') =>
    request<{ patient_id: string; scheduled: Array<{ id: string; scheduledFor: string; channel: string; milestoneDay: number }> }>(`/api/worker/patients/${encodeURIComponent(patientId)}/schedule-six-months`, { method: 'POST', body: json({ language, preferred_hour, frequency }) }),
  workerDueBrowserCalls: () => request<Array<{ id: string; patient_id: string; patient_name: string; scheduledFor: string; language: 'en' | 'kn'; channel: string; status: string; notes: string; isDue?: boolean; isOverdue?: boolean }>>('/api/worker/browser-calls/due'),
  workerCompleteBrowserCall: (checkinId: string, session_id?: string, notes = '') =>
    request<{ id: string; status: string; outcome?: string }>(`/api/worker/browser-calls/${encodeURIComponent(checkinId)}/complete`, { method: 'POST', body: json({ session_id, notes }) }),
  workerEnrolDraft: (input: { reference: string; language: 'en' | 'kn'; contact_method: string; consent: boolean }) =>
    request<{ id: string; status: string; demo_only: false }>('/api/health-workers/enrolments', { method: 'POST', body: json(input) }),
  professionalApply: (input: { role: string; area: string; credentials?: string; availability: string; consent: boolean; full_name?: string; email?: string; organization?: string; registration_body?: string; registration_number?: string }, idempotencyKey?: string) =>
    request<{ id: string; status: string; demo_only: boolean; message?: string }>('/api/professionals/applications', { method: 'POST', body: json(input), headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {} }),
  reports: () => request<Report[]>('/api/reports'),
  uploadReport: (file: File, category: ReportCategory) => {
    const form = new FormData(); form.append('file', file); form.append('category', category);
    return request<Report>('/api/reports', { method: 'POST', body: form });
  },
  deleteReport: (id: string) => request<{ status: string }>(`/api/reports/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  reportDownloadUrl: (id: string) => request<{ url: string; expires_at: string }>(`/api/reports/${encodeURIComponent(id)}/download-url`, { method: 'POST' }),
  processReport: (id: string) => request<{ ocrStatus: string }>(`/api/reports/${encodeURIComponent(id)}/process`, { method: 'POST', body: json({ extract_text: true, summarize: true }) }),
  reportSummary: (id: string) => request<ReportSummary>(`/api/reports/${encodeURIComponent(id)}/summary`),
  requestReportReview: (id: string) => request<{ case_id: string; message: string }>(`/api/reports/${encodeURIComponent(id)}/review-request`, { method: 'POST' }),
  revokeReportShare: (id: string, shareId: string) => request<{ revoked: boolean }>(`/api/reports/${encodeURIComponent(id)}/shares/${encodeURIComponent(shareId)}`, { method: 'DELETE' }),
  rescanReport: (id: string) => request<{ status: string }>(`/api/reports/${encodeURIComponent(id)}/rescan`, { method: 'POST' }),
  consents: () => request<Consents>('/api/mothers/consents'),
  setConsent: (consent_type: ConsentType, granted: boolean) => request<{ changed: boolean }>('/api/mothers/consents', { method: 'POST', body: json({ consent_type, granted }) }),
  dataRequests: () => request<DataRequest[]>('/api/mothers/data-requests'),
  requestDeletion: () => request<{ message: string }>('/api/mothers/deletion-request', { method: 'POST' }),
  cancelDeletion: () => request<{ message: string }>('/api/mothers/deletion-request', { method: 'DELETE' }),
  caseReports: (caseId: string) => request<{ reports: StaffReport[]; reason: string | null }>(`/api/cases/${encodeURIComponent(caseId)}/reports`),
  caseReportDownloadUrl: (caseId: string, reportId: string) => request<{ url: string }>(`/api/cases/${encodeURIComponent(caseId)}/reports/${encodeURIComponent(reportId)}/download-url`, { method: 'POST' }),
  caseReportSummary: (caseId: string, reportId: string) => request<ReportSummary>(`/api/cases/${encodeURIComponent(caseId)}/reports/${encodeURIComponent(reportId)}/summary`),
  reviewReport: (caseId: string, reportId: string, action: 'start' | 'complete', note: string) => request<{ reviewStatus: string }>(`/api/cases/${encodeURIComponent(caseId)}/reports/${encodeURIComponent(reportId)}/review`, { method: 'POST', body: json({ action, note }) }),
  assignableStaff: () => request<Array<{ id: string; email: string; role: string }>>('/api/cases/assignable-staff'),
  assignCase: (id: string, staff_account_id: string) => request<{ id: string; status: string }>(`/api/cases/${encodeURIComponent(id)}/assign`, { method: 'POST', body: json({ staff_account_id }) }),
  caseDetail: (id: string) => request<CaseDetail>(`/api/cases/${encodeURIComponent(id)}`),
  updateCaseVersioned: (id: string, status: string, detail: string, version: number) =>
    request<{ id: string; status: string; demo_only: boolean }>(`/api/cases/${encodeURIComponent(id)}`, { method: 'PATCH', body: json({ status, detail }), headers: { 'If-Match': String(version) } }),
  revokeAllSessions: () => request<{ revoked: number }>('/api/auth/sessions/revoke-all', { method: 'POST' }),
  acceptInvitation: (token: string, password: string) => request<{ staff_account_id: string; status: string }>('/api/staff/invitations/accept', { method: 'POST', body: json({ token, password }) }),
  admin: {
    applications: (status: 'PENDING_REVIEW' | 'APPROVED' | 'REJECTED' | 'ALL' = 'PENDING_REVIEW') => request<StaffApplication[]>(`/api/admin/staff/applications?status=${status}`),
    approve: (id: string, reason: string, key: string) => request<{ status: string; staff_account_id: string; accept_url: string }>(`/api/admin/staff/applications/${encodeURIComponent(id)}/approve`, { method: 'POST', body: json({ reason }), headers: { 'Idempotency-Key': key } }),
    reject: (id: string, reason: string, key: string) => request<{ status: string }>(`/api/admin/staff/applications/${encodeURIComponent(id)}/reject`, { method: 'POST', body: json({ reason }), headers: { 'Idempotency-Key': key } }),
    accounts: () => request<StaffAccount[]>('/api/admin/staff/accounts'),
    setStatus: (id: string, action: 'approve' | 'suspend' | 'reinstate' | 'revoke', reason: string) => request<{ status: string; sessions_revoked: number }>(`/api/admin/staff/accounts/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: json({ reason }) }),
    setRole: (id: string, role: StaffRole, reason: string) => request<{ role: string }>(`/api/admin/staff/accounts/${encodeURIComponent(id)}/role`, { method: 'POST', body: json({ role, reason }) }),
    revokeSessions: (id: string) => request<{ sessions_revoked: number }>(`/api/admin/staff/accounts/${encodeURIComponent(id)}/revoke-sessions`, { method: 'POST' }),
    invite: (email: string, role: StaffRole) => request<Invitation>('/api/admin/staff/invitations', { method: 'POST', body: json({ email, role }) }),
    audit: (limit = 50) => request<AuditRow[]>(`/api/admin/audit?limit=${limit}`),
  },
};

export function casesWebSocket(): WebSocket {
  const configured = import.meta.env.VITE_WS_BASE_URL as string | undefined;
  const wsBase = configured || (base ? base.replace(/^http/, 'ws') : `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}`);
  return new WebSocket(`${wsBase.replace(/\/$/, '')}/ws/cases`);
}
