/**
 * Audio processing, Voice Activity Detection (VAD), and Turn Detection helpers for MaaSaathi.
 *
 * Implements:
 * 1. Conversational sentence boundary splitting for streaming TTS.
 * 2. RMS energy calculation from Web Audio time-domain data.
 * 3. Dynamic adaptive thresholding for echo suppression and barge-in.
 * 4. Intelligent end-of-turn detection respecting natural maternal speech pauses.
 */

/**
 * Splits conversational text into speakable sentence chunks for low-latency streaming TTS.
 * Sentence 1 is synthesized and played immediately while remaining sentences buffer in the background.
 */
export function splitSentences(text: string): string[] {
  if (!text || !text.trim()) return [];
  const trimmed = text.trim();

  // Protect common medical titles and mid-sentence abbreviations
  const protectedText = trimmed
    .replace(/\bDr\./gi, 'Dr__DOT__')
    .replace(/\bNo\./gi, 'No__DOT__')
    .replace(/\bProf\./gi, 'Prof__DOT__')
    .replace(/\bMr\./gi, 'Mr__DOT__')
    .replace(/\bMrs\./gi, 'Mrs__DOT__')
    .replace(/\bMs\./gi, 'Ms__DOT__')
    .replace(/\bA\.(?=M\.)/gi, 'A__DOT__')
    .replace(/\bP\.(?=M\.)/gi, 'P__DOT__')
    .replace(/\be\.g\./gi, 'e__DOT__g__DOT__')
    .replace(/\bi\.e\./gi, 'i__DOT__e__DOT__');

  // Match sentences ending in ., !, ?, ।, or newlines
  const rawChunks = protectedText.match(/[^.!?।\n]+[.!?।\n]+|[^.!?।\n]+$/g) || [protectedText];

  return rawChunks
    .map(c => c
      .replace(/Dr__DOT__/g, 'Dr.')
      .replace(/No__DOT__/g, 'No.')
      .replace(/Prof__DOT__/g, 'Prof.')
      .replace(/Mr__DOT__/g, 'Mr.')
      .replace(/Mrs__DOT__/g, 'Mrs.')
      .replace(/Ms__DOT__/g, 'Ms.')
      .replace(/A__DOT__/g, 'A.')
      .replace(/P__DOT__/g, 'P.')
      .replace(/e__DOT__g__DOT__/g, 'e.g.')
      .replace(/i__DOT__e__DOT__/g, 'i.e.')
      .trim()
    )
    .filter(c => c.length > 0);
}

/**
 * Calculates normalized Root Mean Square (RMS) volume from Web Audio Analyser byte data.
 * @param timeDomainData 8-bit unsigned integer array from AnalyserNode.getByteTimeDomainData
 * @returns Normalized RMS energy in range [0.0, 1.0]
 */
export function calculateRms(timeDomainData: Uint8Array): number {
  if (!timeDomainData || timeDomainData.length === 0) return 0;
  let sumSquares = 0;
  for (let i = 0; i < timeDomainData.length; i++) {
    // 128 is center/zero amplitude in 8-bit time-domain data
    const deviation = (timeDomainData[i] - 128) / 128;
    sumSquares += deviation * deviation;
  }
  return Math.sqrt(sumSquares / timeDomainData.length);
}

/**
 * Computes dynamic VAD threshold with acoustic echo suppression during AI playback.
 * During AI playback, threshold is elevated to prevent device speaker bleed from self-triggering transcription.
 */
export function getAdaptiveThreshold(ambientNoise: number, isAiSpeaking: boolean): number {
  const safeAmbient = Math.max(0.015, Math.min(ambientNoise, 0.25));
  if (isAiSpeaking) {
    // Elevated threshold for barge-in: requires deliberate maternal voice above speaker output
    return Math.max(0.085, safeAmbient * 2.4);
  }
  // Normal listening threshold: sensitive to soft-spoken postpartum mothers
  return Math.max(0.035, safeAmbient * 1.7);
}

/**
 * Intelligent end-of-turn detection that does not cut mothers off during natural pauses.
 *
 * Requirements:
 * - Minimum speech duration (minSpeechMs) to reject transient noise or clicks.
 * - Sustained silence duration (endSilenceMs) to ensure mother has completed her thought,
 *   allowing natural mid-sentence pauses of 400-800ms without interruption.
 */
export function isEndOfTurn(
  hasSpoken: boolean,
  speechDurationMs: number,
  silenceDurationMs: number,
  minSpeechMs = 380,
  endSilenceMs = 1350
): boolean {
  if (!hasSpoken) return false;
  // If user only made a brief click or cough (< 380ms), do not treat as a turn
  if (speechDurationMs < minSpeechMs) return false;
  // If silence has reached the end-of-turn threshold, commit turn
  return silenceDurationMs >= endSilenceMs;
}

/**
 * Formats millisecond latency into clean human-readable text.
 */
export function formatLatency(latencyMs: number): string {
  if (latencyMs <= 0) return '0ms';
  if (latencyMs < 1000) return `${Math.round(latencyMs)}ms`;
  return `${(latencyMs / 1000).toFixed(2)}s`;
}
