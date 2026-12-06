export type ApiStatus = 'idle' | 'pending' | 'success' | 'empty' | 'validation_error' | 'unauthorized' | 'forbidden' | 'offline' | 'timeout' | 'server_error' | 'unavailable';

export type SourceLabel = 'mother_reported' | 'uploaded_record' | 'professional_verified' | 'ai_extracted_unverified';
export type HandoffStatus = 'created' | 'assigned' | 'acknowledged' | 'contacted' | 'unresolved' | 'completed' | 'escalated' | 'unavailable';
export type CallState = 'IDLE' | 'SCHEDULED' | 'INCOMING_RINGING' | 'ANSWERING' | 'CONNECTING' | 'ACTIVE_LISTENING' | 'ACTIVE_THINKING' | 'ACTIVE_SPEAKING' | 'RECONNECTING' | 'CALL_ENDED' | 'MISSED' | 'DECLINED' | 'CALL_FAILED' | 'BACKEND_UNAVAILABLE' | 'HUMAN_HANDOFF_REQUESTED';

export interface ApiError { code: string; message: string; requestId?: string; retryable: boolean; fieldErrors?: Record<string, string>; }
export interface ApiEnvelope<T> { status: ApiStatus; data?: T; error?: ApiError; requestId?: string; }

export interface MotherProfile { id: string; preferredLanguage: 'en' | 'kn'; deliveryDate?: string; contactMethod: 'personal_phone' | 'shared_phone' | 'contact_person' | 'none'; safeContact?: { allowed: boolean; windows: string[] }; consent: { storeReports: boolean; aiContact: boolean; professionalSharing: boolean; familyOutreach: boolean }; }
export interface ReportRecord { id: string; filename: string; sizeBytes: number; mimeType: string; uploadedAt: string; source: SourceLabel; status: 'uploaded' | 'processing' | 'review_required' | 'verified' | 'error'; extractedFields?: Array<{ label: string; value: string; unit?: string; certainty: 'uncertain' | 'ai_extracted' | 'professional_verified' }>; }
export interface TimelineItem { id: string; occurredAt: string; label: string; source: SourceLabel; status: 'pending_review' | 'accepted' | 'resolved'; detail?: string; }
export interface CallSession { id: string; state: CallState; language: 'en' | 'kn'; captionsEnabled: boolean; microphone: 'unknown' | 'requested' | 'granted' | 'denied'; sequence: number; }
export interface HandoffCase { id: string; createdAt: string; priority: 'routine' | 'urgent'; status: HandoffStatus; reason: string; motherReference: string; consentSummary: string; }
export interface ProfessionalApplication { role: string; credentials: string; serviceArea: string; availability: string; consent: boolean; }
