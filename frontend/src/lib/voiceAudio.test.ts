import { describe, it, expect } from 'vitest';
import { splitSentences, calculateRms, getAdaptiveThreshold, isEndOfTurn, formatLatency } from './voiceAudio';

describe('splitSentences', () => {
  it('splits multi-sentence English text into speakable chunks', () => {
    const text = "I am sorry you are feeling so tired. Have you had a chance to rest today? Please take care.";
    const chunks = splitSentences(text);
    expect(chunks).toHaveLength(3);
    expect(chunks[0]).toBe("I am sorry you are feeling so tired.");
    expect(chunks[1]).toBe("Have you had a chance to rest today?");
    expect(chunks[2]).toBe("Please take care.");
  });

  it('splits Kannada conversational sentences with native punctuation', () => {
    const text = "ನಿಮಗೆ ಜ್ವರ ಹೇಗಿದೆ? ದಯವಿಟ್ಟು ಡಾಕ್ಟರ್ ಅವರನ್ನು ಸಂಪರ್ಕಿಸಿ. ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ.";
    const chunks = splitSentences(text);
    expect(chunks).toHaveLength(3);
    expect(chunks[0]).toBe("ನಿಮಗೆ ಜ್ವರ ಹೇಗಿದೆ?");
    expect(chunks[1]).toBe("ದಯವಿಟ್ಟು ಡಾಕ್ಟರ್ ಅವರನ್ನು ಸಂಪರ್ಕಿಸಿ.");
    expect(chunks[2]).toBe("ವಿಶ್ರಾಂತಿ ಪಡೆಯಿರಿ.");
  });

  it('preserves medical titles and abbreviations without false breaks', () => {
    const text = "Please call Dr. Rao tomorrow at 10:00 A.M. She will check your recovery.";
    const chunks = splitSentences(text);
    expect(chunks).toHaveLength(2);
    expect(chunks[0]).toBe("Please call Dr. Rao tomorrow at 10:00 A.M.");
    expect(chunks[1]).toBe("She will check your recovery.");
  });

  it('handles empty or single-sentence input gracefully', () => {
    expect(splitSentences("")).toEqual([]);
    expect(splitSentences("Take care.")).toEqual(["Take care."]);
  });
});

describe('calculateRms', () => {
  it('returns 0 for silent time-domain data centered at 128', () => {
    const silent = new Uint8Array([128, 128, 128, 128, 128]);
    expect(calculateRms(silent)).toBe(0);
  });

  it('returns positive RMS for active audio signal', () => {
    const active = new Uint8Array([128, 180, 76, 200, 56]);
    const rms = calculateRms(active);
    expect(rms).toBeGreaterThan(0.3);
  });
});

describe('getAdaptiveThreshold', () => {
  it('sets higher threshold during AI speech to prevent speaker self-transcription', () => {
    const ambient = 0.03;
    const idleThreshold = getAdaptiveThreshold(ambient, false);
    const bargeInThreshold = getAdaptiveThreshold(ambient, true);
    expect(bargeInThreshold).toBeGreaterThan(idleThreshold);
    expect(bargeInThreshold).toBeGreaterThanOrEqual(0.085);
  });
});

describe('isEndOfTurn', () => {
  it('does NOT trigger end-of-turn if mother has not spoken', () => {
    expect(isEndOfTurn(false, 0, 2000)).toBe(false);
  });

  it('does NOT trigger end-of-turn during natural pauses under 1350ms', () => {
    // Mother spoke for 2 seconds, paused for 600ms (natural breath/pause)
    expect(isEndOfTurn(true, 2000, 600)).toBe(false);
    expect(isEndOfTurn(true, 2000, 1000)).toBe(false);
  });

  it('rejects short transient clicks under 380ms', () => {
    // Cough or click lasting only 200ms
    expect(isEndOfTurn(true, 200, 1500)).toBe(false);
  });

  it('triggers end-of-turn once silence reaches 1350ms after sustained speech', () => {
    expect(isEndOfTurn(true, 1500, 1400)).toBe(true);
    expect(isEndOfTurn(true, 3000, 1500)).toBe(true);
  });
});

describe('formatLatency', () => {
  it('formats milliseconds and seconds correctly', () => {
    expect(formatLatency(450)).toBe('450ms');
    expect(formatLatency(1420)).toBe('1.42s');
  });
});
