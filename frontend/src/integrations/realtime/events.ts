import type { CallState, HandoffStatus } from '../api/contracts';

export type RealtimeEventName = 'call.incoming' | 'call.cancelled' | 'call.accepted' | 'call.connected' | 'call.state_changed' | 'call.transcript_partial' | 'call.transcript_final' | 'call.audio_chunk' | 'call.ended' | 'call.failed' | 'handoff.created' | 'handoff.assigned' | 'handoff.acknowledged' | 'handoff.status_changed';

export interface RealtimeEnvelope<TPayload> { event: RealtimeEventName; eventId: string; correlationId: string; sequence: number; occurredAt: string; payload: TPayload; }
export interface CallStateChangedPayload { sessionId: string; state: CallState; reason?: string; }
export interface TranscriptPayload { sessionId: string; text: string; final: boolean; language: 'en' | 'kn'; }
export interface HandoffStatusPayload { caseId: string; status: HandoffStatus; actorRole: 'system' | 'worker' | 'professional'; }

export interface RealtimeTransport {
  connect(): Promise<void>;
  disconnect(): Promise<void>;
  onEvent(handler: (event: RealtimeEnvelope<unknown>) => void): () => void;
  send(event: RealtimeEventName, payload: unknown): Promise<void>;
}

export const realtimeContractVersion = '1.0';
