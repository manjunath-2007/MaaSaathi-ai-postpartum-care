import { useEffect, useRef, useState, useCallback } from 'react';
import { Check, Copy, Cpu, HeartHandshake, MessageSquare, Mic, MicOff, Phone, PhoneOff, Play, Radio, Send, Sparkles, Volume2, VolumeX, Wifi, WifiOff } from 'lucide-react';
import { WorkspaceShell, PageTop } from '../components/Shells';
import { useI18n } from '../i18n';
import { Badge, Button, Notice, SelectField } from '../components/ui';
import { AiAuroraBlob } from '../components/lightswind/ai-aurora-blob';
import { services, type LanguageCode, type VoiceMessage, type VoiceSession, type VoiceTurn } from '../integrations/api/services';
import { splitSentences, calculateRms, getAdaptiveThreshold, isEndOfTurn, formatLatency } from '../lib/voiceAudio';

const SESSION_ID = 'maasaathi-voice-session';
const GREETING_KEY = 'maasaathi-voice-greeting';
const VAD_INTERVAL_MS = 40;

interface LatencyHud {
  sttMs?: number;
  llmMs?: number;
  ttsMs?: number;
  ttfaMs?: number;
  firstSentenceMs?: number;
}

export function ConnectedTalkPage() {
  const { text, language: uiLanguage } = useI18n();
  const [language, setLanguage] = useState<LanguageCode>(uiLanguage === 'kn' ? 'kn-IN' : 'en-IN');
  const [session, setSession] = useState<VoiceSession | null>(null);
  const [transcript, setTranscript] = useState<VoiceMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [userSpeaking, setUserSpeaking] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [autoVoice, setAutoVoice] = useState(true);
  const [handsFree, setHandsFree] = useState(true);
  const [error, setError] = useState('');
  const [audioError, setAudioError] = useState('');
  const [lastDecision, setLastDecision] = useState<VoiceTurn | null>(null);
  const [backendReady, setBackendReady] = useState<boolean | null>(null);
  const [ollamaAvailable, setOllamaAvailable] = useState<boolean | null>(null);
  const [latencyHud, setLatencyHud] = useState<LatencyHud | null>(null);
  const [bargeInNotice, setBargeInNotice] = useState(false);
  const [showChat, setShowChat] = useState(false);
  const [dueCheckin, setDueCheckin] = useState<{ id: string; scheduledFor: string; notes: string; isDue: boolean } | null>(null);
  const [activeCheckinId, setActiveCheckinId] = useState<string | null>(null);
  const [dialConfirmOpen, setDialConfirmOpen] = useState(false);
  const [callAttempted, setCallAttempted] = useState(false);
  const [callOutcome, setCallOutcome] = useState<'connected' | 'unanswered' | 'call_later' | 'callback_requested' | null>(null);
  const [callOutcomeStatus, setCallOutcomeStatus] = useState('');
  const [copiedNumber, setCopiedNumber] = useState(false);

  useEffect(() => {
    void services.dueBrowserCalls().then(items => {
      if (items.length > 0) setDueCheckin(items[0]);
    }).catch(() => {});
  }, []);

  // References for live audio streams and VAD loop
  const autoVoiceRef = useRef(true);
  const handsFreeRef = useRef(true);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recordingChunksRef = useRef<Blob[]>([]);
  const discardRecordingRef = useRef(false);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const audioSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const audioQueueRef = useRef<{ buffer: AudioBuffer; text: string }[]>([]);
  const audioRequestRef = useRef(0);
  const pendingTtsRef = useRef(0);
  const lifecycleRef = useRef(0);
  const abortControllerRef = useRef<AbortController | null>(null);
  const vadIntervalRef = useRef<number | null>(null);

  // VAD state trackers
  const ambientNoiseRef = useRef(0.025);
  const speechDetectedRef = useRef(false);
  const speechStartTimestampRef = useRef<number | null>(null);
  const lastSpeechTimestampRef = useRef<number | null>(null);
  const speechEndTimestampRef = useRef<number | null>(null);
  const isSpeakingRef = useRef(false);

  // Update refs on state changes
  useEffect(() => { autoVoiceRef.current = autoVoice; }, [autoVoice]);
  useEffect(() => { handsFreeRef.current = handsFree; }, [handsFree]);
  useEffect(() => { isSpeakingRef.current = speaking; }, [speaking]);

  const unlockAudio = () => {
    try {
      const context = audioContextRef.current ?? new AudioContext();
      audioContextRef.current = context;
      if (context.state === 'suspended') {
        void context.resume().catch(() => setAudioError(text('Audio playback could not be enabled.', 'ಧ್ವನಿ ಪ್ಲೇಬ್ಯಾಕ್ ಸಕ್ರಿಯಗೊಳಿಸಲಾಗಲಿಲ್ಲ.')));
      }
    } catch {
      setAudioError(text('Audio playback is not supported by this browser.', 'ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಧ್ವನಿ ಪ್ಲೇಬ್ಯಾಕ್ ಲಭ್ಯವಿಲ್ಲ.'));
    }
  };

  const stopAudio = (isBargeIn = false) => {
    audioRequestRef.current += 1;
    pendingTtsRef.current = 0;
    audioQueueRef.current = [];
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
    if (audioSourceRef.current) {
      audioSourceRef.current.onended = null;
      try { audioSourceRef.current.stop(); } catch { /* ignore */ }
      audioSourceRef.current = null;
    }
    setSpeaking(false);
    isSpeakingRef.current = false;
    if (isBargeIn) {
      setBargeInNotice(true);
      window.setTimeout(() => setBargeInNotice(false), 2400);
    }
  };

  const stopMic = (discard = true) => {
    if (vadIntervalRef.current !== null) {
      window.clearInterval(vadIntervalRef.current);
      vadIntervalRef.current = null;
    }
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      discardRecordingRef.current = discard;
      try { recorderRef.current.stop(); } catch { /* ignore */ }
    } else {
      streamRef.current?.getTracks().forEach(track => track.stop());
      streamRef.current = null;
    }
    speechDetectedRef.current = false;
    speechStartTimestampRef.current = null;
    lastSpeechTimestampRef.current = null;
    setListening(false);
    setUserSpeaking(false);
  };

  // Play next audio buffer in queue
  const playNextInQueue = useCallback(() => {
    if (audioQueueRef.current.length === 0) {
      if (pendingTtsRef.current > 0) {
        // More sentences are still synthesizing; wait for them instead of ending speech early
        return;
      }
      setSpeaking(false);
      isSpeakingRef.current = false;
      // When AI finishes speaking all sentences, auto-recover microphone in hands-free mode
      if (handsFreeRef.current && session && !busy && !transcribing) {
        window.setTimeout(() => {
          if (!isSpeakingRef.current && pendingTtsRef.current === 0 && !listening) {
            void startListening();
          }
        }, 300);
      }
      return;
    }

    const next = audioQueueRef.current.shift();
    if (!next) return;

    const context = audioContextRef.current;
    if (!context) return;

    setSpeaking(true);
    isSpeakingRef.current = true;
    const source = context.createBufferSource();
    source.buffer = next.buffer;
    source.connect(context.destination);
    source.onended = () => {
      if (audioSourceRef.current === source) {
        audioSourceRef.current = null;
        playNextInQueue();
      }
    };
    audioSourceRef.current = source;
    try { source.start(); } catch { playNextInQueue(); }
  }, [session, busy, transcribing, listening]);

  // Streaming Sentence-Chunked TTS Synthesis
  const speakStreamed = async (spokenText: string, lang = session?.language ?? language) => {
    if (!autoVoiceRef.current || !spokenText.trim()) return;
    stopAudio();
    setAudioError('');
    unlockAudio();

    const chunks = splitSentences(spokenText);
    if (chunks.length === 0) return;

    const lifecycle = lifecycleRef.current;
    const currentAudioReq = audioRequestRef.current;
    const abortCtrl = new AbortController();
    abortControllerRef.current = abortCtrl;
    const ttsStart = performance.now();
    let firstChunkDelivered = false;
    pendingTtsRef.current = chunks.length;

    // Fire TTS requests in parallel while safely catching rejections so no chunk triggers an unhandled rejection
    const fetchPromises = chunks.map(sentence =>
      services.tts(sentence, lang, abortCtrl.signal).then(
        blob => ({ ok: true as const, blob }),
        error => ({ ok: false as const, error }),
      ),
    );

    for (let i = 0; i < chunks.length; i++) {
      const sentence = chunks[i];
      try {
        const res = await fetchPromises[i];
        if (!res.ok) throw res.error;
        const blob = res.blob;
        if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;

        const context = audioContextRef.current;
        if (!context) continue;
        if (context.state === 'suspended') await context.resume();

        const audioBuffer = await context.decodeAudioData(await blob.arrayBuffer());
        if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;

        if (!firstChunkDelivered) {
          firstChunkDelivered = true;
          const ttsDuration = Math.round(performance.now() - ttsStart);
          const speechEnd = speechEndTimestampRef.current;
          const ttfa = speechEnd ? Math.round(performance.now() - speechEnd) : ttsDuration;
          setLatencyHud(prev => ({
            ...prev,
            ttsMs: ttsDuration,
            ttfaMs: ttfa,
          }));

          // Play chunk 0 immediately!
          setSpeaking(true);
          isSpeakingRef.current = true;
          const source = context.createBufferSource();
          source.buffer = audioBuffer;
          source.connect(context.destination);
          source.onended = () => {
            if (audioSourceRef.current === source) {
              audioSourceRef.current = null;
              playNextInQueue();
            }
          };
          audioSourceRef.current = source;
          source.start();
        } else {
          // Enqueue subsequent chunks to play seamlessly (even if previous chunk already finished)
          audioQueueRef.current.push({ buffer: audioBuffer, text: sentence });
          if (!audioSourceRef.current) {
            playNextInQueue();
          }
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;
        // Non-fatal for individual chunks
        if (i === 0) {
          stopAudio();
          setAudioError(err instanceof Error ? err.message : 'Speech audio unavailable. Text reply is visible.');
        }
      } finally {
        if (lifecycle === lifecycleRef.current && currentAudioReq === audioRequestRef.current) {
          pendingTtsRef.current = Math.max(0, pendingTtsRef.current - 1);
          if (pendingTtsRef.current === 0 && !audioSourceRef.current && audioQueueRef.current.length === 0) {
            playNextInQueue();
          }
        }
      }
    }
  };

  // Commit an automated or manual recorded turn
  const commitTurn = (audioBlob: Blob) => {
    if (!session || !audioBlob || audioBlob.size < 64) {
      if (handsFreeRef.current) void startListening();
      return;
    }
    const speechEnd = performance.now();
    speechEndTimestampRef.current = speechEnd;
    setTranscribing(true);
    setError('');

    const lifecycle = lifecycleRef.current;
    const sttClientStart = performance.now();

    void services.transcribeAudio(audioBlob, session.language, session.session_id)
      .then(async (result) => {
        if (lifecycle !== lifecycleRef.current) return;
        const sttMs = Math.round(performance.now() - sttClientStart);
        const transcriptText = (result.transcript || '').trim();

        if (!transcriptText) {
          // Ambient silence or unrecognized murmur: smoothly re-arm listening without scary error
          if (handsFreeRef.current) void startListening();
          return;
        }

        setDraft(transcriptText);
        setTranscript(prev => [...prev, { role: 'mother', text: transcriptText, created_at: new Date().toISOString() }]);
        setBusy(true);

        const turnClientStart = performance.now();
        const abortCtrl = new AbortController();
        abortControllerRef.current = abortCtrl;
        const currentAudioReq = ++audioRequestRef.current;
        audioQueueRef.current = [];
        let firstSentenceEnqueued = false;
        let ttsChain = Promise.resolve();

        const enqueueSentenceTts = (sentenceText: string, idx: number) => {
          if (!autoVoiceRef.current) return;
          pendingTtsRef.current += 1;
          const ttsStart = performance.now();
          const fetchPromise = services.tts(sentenceText, session.language, abortCtrl.signal);
          ttsChain = ttsChain.then(async () => {
            if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;
            try {
              const blob = await fetchPromise;
              if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;
              const context = audioContextRef.current ?? new AudioContext();
              audioContextRef.current = context;
              if (context.state === 'suspended') await context.resume();
              const audioBuffer = await context.decodeAudioData(await blob.arrayBuffer());
              if (lifecycle !== lifecycleRef.current || currentAudioReq !== audioRequestRef.current) return;

              if (!firstSentenceEnqueued) {
                firstSentenceEnqueued = true;
                const ttsDuration = Math.round(performance.now() - ttsStart);
                const ttfa = Math.round(performance.now() - speechEnd);
                setLatencyHud(prev => ({ ...prev, ttsMs: ttsDuration, ttfaMs: ttfa }));
                setSpeaking(true);
                isSpeakingRef.current = true;
                const source = context.createBufferSource();
                source.buffer = audioBuffer;
                source.connect(context.destination);
                source.onended = () => {
                  if (audioSourceRef.current === source) {
                    audioSourceRef.current = null;
                    playNextInQueue();
                  }
                };
                audioSourceRef.current = source;
                source.start();
              } else {
                audioQueueRef.current.push({ buffer: audioBuffer, text: sentenceText });
                if (!audioSourceRef.current) {
                  playNextInQueue();
                }
              }
            } catch (ttsErr) {
              if (ttsErr instanceof DOMException && ttsErr.name === 'AbortError') return;
              if (idx === 0) {
                setAudioError(ttsErr instanceof Error ? ttsErr.message : 'Speech audio unavailable. Text reply is visible.');
              }
            } finally {
              if (lifecycle === lifecycleRef.current && currentAudioReq === audioRequestRef.current) {
                pendingTtsRef.current = Math.max(0, pendingTtsRef.current - 1);
                if (pendingTtsRef.current === 0 && !audioSourceRef.current && audioQueueRef.current.length === 0) {
                  playNextInQueue();
                }
              }
            }
          });
        };

        try {
          const reply = await services.turnStream(
            session.session_id,
            transcriptText,
            (sentence, idx) => enqueueSentenceTts(sentence, idx),
            false,
            abortCtrl.signal,
          );
          if (lifecycle !== lifecycleRef.current) return;

          const turnMs = Math.round(performance.now() - turnClientStart);
          setLastDecision(reply);
          setTranscript(prev => [...prev, { role: 'assistant', text: reply.reply, created_at: new Date().toISOString() }]);
          setDraft('');

          setLatencyHud(prev => ({
            ...prev,
            sttMs,
            llmMs: reply.latency?.llm_total_ms ?? turnMs,
            firstSentenceMs: reply.latency?.first_sentence_ms,
          }));

          if (!autoVoiceRef.current && handsFreeRef.current) {
            void startListening();
          }
        } catch (err) {
          if (err instanceof DOMException && err.name === 'AbortError') return;
          if (lifecycle !== lifecycleRef.current) return;
          setError(err instanceof Error ? err.message : 'Failed to process message. Please try again.');
          if (handsFreeRef.current) void startListening();
        } finally {
          if (lifecycle === lifecycleRef.current) setBusy(false);
        }
      })
      .catch(err => {
        if (lifecycle !== lifecycleRef.current) return;
        setError(err instanceof Error ? err.message : 'Speech transcription failed.');
        if (handsFreeRef.current) void startListening();
      })
      .finally(() => {
        if (lifecycle === lifecycleRef.current) setTranscribing(false);
      });
  };

  // Start VAD & Media Recording
  const startListening = async () => {
    if (!session) return;
    if (listening || transcribing || busy) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setError(text('Microphone is not supported in this browser. Please type your message.', 'ಈ ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಮೈಕ್ರೋಫೋನ್ ಲಭ್ಯವಿಲ್ಲ.'));
      return;
    }

    unlockAudio();
    setError('');
    setAudioError('');
    const lifecycle = lifecycleRef.current;

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        }
      });

      if (lifecycle !== lifecycleRef.current) {
        stream.getTracks().forEach(t => t.stop());
        return;
      }

      const mimeType = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/mp4']
        .find(type => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);

      streamRef.current = stream;
      recorderRef.current = recorder;
      recordingChunksRef.current = [];
      discardRecordingRef.current = false;

      // Set up Web Audio AnalyserNode for VAD
      const audioCtx = audioContextRef.current ?? new AudioContext();
      audioContextRef.current = audioCtx;
      if (audioCtx.state === 'suspended') await audioCtx.resume();

      const sourceNode = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0.3;
      sourceNode.connect(analyser);
      analyserRef.current = analyser;

      recorder.ondataavailable = e => {
        if (e.data.size) recordingChunksRef.current.push(e.data);
      };

      recorder.onerror = () => {
        stopMic();
        setError(text('Microphone recording encountered an error. You can type instead.', 'ಮೈಕ್ರೋಫೋನ್ ದೋಷ ಎದುರಾಗಿದೆ.'));
      };

      recorder.onstop = () => {
        stream.getTracks().forEach(t => t.stop());
        streamRef.current = null;
        recorderRef.current = null;
        analyserRef.current = null;
        setListening(false);
        setUserSpeaking(false);

        if (discardRecordingRef.current) {
          recordingChunksRef.current = [];
          return;
        }

        const audioBlob = new Blob(recordingChunksRef.current, { type: recorder.mimeType || 'audio/webm' });
        recordingChunksRef.current = [];
        commitTurn(audioBlob);
      };

      recorder.start(100);
      setListening(true);
      speechDetectedRef.current = false;
      speechStartTimestampRef.current = null;
      lastSpeechTimestampRef.current = null;

      // VAD Analysis Loop running every 40ms
      const buffer = new Uint8Array(analyser.frequencyBinCount);
      vadIntervalRef.current = window.setInterval(() => {
        if (!analyserRef.current || recorder.state !== 'recording') return;
        analyserRef.current.getByteTimeDomainData(buffer);
        const rms = calculateRms(buffer);

        const aiIsSpeaking = isSpeakingRef.current;
        const currentThreshold = getAdaptiveThreshold(ambientNoiseRef.current, aiIsSpeaking);

        // Update background noise floor running average during quiet periods
        if (rms < 0.04 && !aiIsSpeaking) {
          ambientNoiseRef.current = ambientNoiseRef.current * 0.95 + rms * 0.05;
        }

        const nowMs = performance.now();

        if (rms >= currentThreshold) {
          // Voice activity detected!
          if (aiIsSpeaking) {
            // Instant Barge-In: Mother interrupted MaaSaathi while it was speaking!
            stopAudio(true);
          }

          if (!speechDetectedRef.current) {
            speechDetectedRef.current = true;
            speechStartTimestampRef.current = nowMs;
            setUserSpeaking(true);
          }
          lastSpeechTimestampRef.current = nowMs;
        } else {
          // Silence frame
          if (speechDetectedRef.current && speechStartTimestampRef.current && lastSpeechTimestampRef.current) {
            const speechDuration = lastSpeechTimestampRef.current - speechStartTimestampRef.current;
            const silenceDuration = nowMs - lastSpeechTimestampRef.current;

            // Intelligent End-of-Turn Pause Detection:
            // Allows natural pauses of 400-800ms; commits only when sustained silence reaches 1350ms
            if (isEndOfTurn(speechDetectedRef.current, speechDuration, silenceDuration, 380, 1350)) {
              if (vadIntervalRef.current !== null) {
                window.clearInterval(vadIntervalRef.current);
                vadIntervalRef.current = null;
              }
              if (recorder.state === 'recording') {
                recorder.stop();
              }
            }
          }
        }
      }, VAD_INTERVAL_MS);

    } catch (err) {
      streamRef.current?.getTracks().forEach(t => t.stop());
      streamRef.current = null;
      setListening(false);
      setError(err instanceof Error && err.name === 'NotAllowedError'
        ? text('Microphone permission denied. Allow microphone access or type your message.', 'ಮೈಕ್ರೋಫೋನ್ ಅನುಮತಿ ನಿರಾಕರಿಸಲಾಗಿದೆ.')
        : text('Could not connect to microphone. Check settings or type your message.', 'ಮೈಕ್ರೋಫೋನ್ ಸಂಪರ್ಕಿಸಲಾಗಲಿಲ್ಲ.'));
    }
  };

  const toggleMic = () => {
    if (listening) {
      stopMic(false);
    } else {
      void startListening();
    }
  };

  const manualSend = async (forcedText?: string) => {
    const msg = (forcedText || draft).trim();
    if (!session || !msg || busy) return;
    unlockAudio();
    stopAudio();
    stopMic();
    setDraft('');
    setBusy(true);
    setError('');
    setAudioError('');

    const lifecycle = lifecycleRef.current;
    setTranscript(prev => [...prev, { role: 'mother', text: msg, created_at: new Date().toISOString() }]);

    const turnClientStart = performance.now();
    try {
      const reply = await services.turn(session.session_id, msg);
      if (lifecycle !== lifecycleRef.current) return;
      const turnMs = Math.round(performance.now() - turnClientStart);

      setLastDecision(reply);
      setTranscript(prev => [...prev, { role: 'assistant', text: reply.reply, created_at: new Date().toISOString() }]);

      setLatencyHud({
        sttMs: 0,
        llmMs: reply.latency?.llm_total_ms ?? turnMs,
        firstSentenceMs: reply.latency?.first_sentence_ms,
      });

      if (autoVoiceRef.current) {
        void speakStreamed(reply.reply, session.language);
      } else if (handsFreeRef.current) {
        void startListening();
      }
    } catch (e) {
      if (lifecycle !== lifecycleRef.current) return;
      setError(e instanceof Error ? e.message : 'Message failed. Please retry.');
    } finally {
      if (lifecycle === lifecycleRef.current) setBusy(false);
    }
  };

  // Mount & cleanup
  useEffect(() => {
    let mounted = true;
    void services.health().then(() => { if (mounted) setBackendReady(true); }).catch(() => { if (mounted) setBackendReady(false); });
    void services.capabilities().then(x => { if (mounted) setOllamaAvailable(x.ollama_available); }).catch(() => { if (mounted) setOllamaAvailable(false); });

    const sid = window.sessionStorage.getItem(SESSION_ID);
    if (sid) {
      void services.messages(sid).then(rows => {
        if (!mounted) return;
        const savedGreeting = window.sessionStorage.getItem(GREETING_KEY) || '';
        setTranscript(savedGreeting ? [{ role: 'assistant', text: savedGreeting, created_at: '' }, ...rows] : rows);
        const savedLang = (window.sessionStorage.getItem('maasaathi-voice-language') || 'en-IN') as LanguageCode;
        setSession({ session_id: sid, mother_id: '', language: savedLang, greeting: savedGreeting });
        setLanguage(savedLang);
      }).catch(() => { window.sessionStorage.removeItem(SESSION_ID); });
    }

    const reportOutcome = async (outcome: 'dialer_opened' | 'connected' | 'unanswered' | 'call_later' | 'callback_requested', target: 'primary' | 'secondary' | 'tele_manas' | 'emergency' = 'primary') => {
    const cid = lastDecision?.case_id;
    if (!cid) return;
    try {
      const res = await services.reportCaseCallOutcome(cid, { outcome, target });
      if (outcome !== 'dialer_opened') {
        setCallOutcome(outcome);
      }
      if (outcome === 'connected') {
        setCallOutcomeStatus(text('Connected status recorded. A qualified professional will complete your assessment.', 'ಸಂಪರ್ಕ ದೃಢೀಕರಿಸಲಾಗಿದೆ. ವೃತ್ತಿಪರರು ಪರಿಶೀಲನೆಯನ್ನು ಪೂರ್ಣಗೊಳಿಸುತ್ತಾರೆ.'));
      } else if (outcome === 'unanswered') {
        setCallOutcomeStatus(text('Attempt recorded. Care coordinator queue has been updated; your case remains open.', 'ಪ್ರಯತ್ನ ದಾಖಲಾಗಿದೆ. ಆರೈಕೆ ಸಂಯೋಜಕರ ಪಟ್ಟಿಯನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ; ಕೇಸ್ ತೆರೆದಿದೆ.'));
      } else if (outcome === 'callback_requested') {
        setCallOutcomeStatus(text('Callback request saved in the care coordinator queue.', 'ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ಉಳಿಸಲಾಗಿದೆ.'));
      } else if (outcome === 'call_later') {
        setCallOutcomeStatus(text('Saved. Your support case remains open whenever you are ready to call.', 'ಉಳಿಸಲಾಗಿದೆ. ನೀವು ಕರೆ ಮಾಡಲು ಸಿದ್ಧರಾದಾಗ ನಿಮ್ಮ ಕೇಸ್ ತೆರೆದಿರುತ್ತದೆ.'));
      }
      if (res.status) {
        setCallOutcomeStatus(prev => prev ? `${prev} (${res.status})` : prev);
      }
    } catch {
      setError(text('Could not record call outcome.', 'ಕರೆ ಫಲಿತಾಂಶವನ್ನು ದಾಖಲಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ.'));
    }
  };

  const handoffCard = lastDecision?.case_id ? (
    <div className="card card--peach" style={{ marginTop: 14, textAlign: 'left' }} role="region" aria-label={text('Human support handoff', 'ಮಾನವ ಬೆಂಬಲ ಹಸ್ತಾಂತರ')}>
      <div className="card-header">
        <div>
          <Badge tone={lastDecision.decision === 'URGENT_ESCALATION' ? 'danger' : 'rose'}>
            {lastDecision.decision === 'URGENT_ESCALATION' ? text('Urgent human support', 'ತುರ್ತು ಮಾನವ ಬೆಂಬಲ') : text('Human support recommended', 'ಮಾನವ ಬೆಂಬಲ ಶಿಫಾರಸು')}
          </Badge>
          <h3 style={{ marginTop: 8 }}>{text('Case', 'ಕೇಸ್')}: {lastDecision.case_id}</h3>
        </div>
        <HeartHandshake size={22} color="var(--berry)" />
      </div>
      <p style={{ fontSize: 14, marginTop: 6 }}>
        {lastDecision.handoff?.explanation || text('Direct support from a qualified healthcare worker is recommended.', 'ಅರ್ಹ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರ ನೇರ ಬೆಂಬಲವನ್ನು ಶಿಫಾರಸು ಮಾಡಲಾಗಿದೆ.')}
      </p>

      {(lastDecision.decision === 'URGENT_ESCALATION' || lastDecision.handoff?.priority === 'urgent') && (
        <div style={{ marginTop: 10 }}>
          <a className="button button--danger" href="tel:112" onClick={() => void reportOutcome('dialer_opened', 'emergency')}>
            <Phone size={16} /> {text('Emergency Help (Call 112 immediately)', 'ತುರ್ತು ಸಹಾಯ (ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ)')}
          </a>
        </div>
      )}

      {lastDecision.handoff?.primary_contact ? (
        <div style={{ marginTop: 12, padding: 12, borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div>
              <strong>{lastDecision.handoff.primary_contact.name}</strong>
              <p className="muted" style={{ fontSize: 12, margin: '2px 0 0' }}>
                {lastDecision.handoff.primary_contact.role.replaceAll('_', ' ')} · {lastDecision.handoff.primary_contact.availability_status} · {lastDecision.handoff.primary_contact.phone}
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Button type="button" icon={<Phone size={15} />} onClick={() => setDialConfirmOpen(true)}>
                {text('Call Healthcare Worker', 'ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರಿಗೆ ಕರೆ ಮಾಡಿ')}
              </Button>
              <Button
                type="button"
                variant="secondary"
                icon={copiedNumber ? <Check size={15} /> : <Copy size={15} />}
                onClick={() => {
                  const ph = lastDecision.handoff?.primary_contact?.phone || '';
                  if (ph && navigator.clipboard) {
                    void navigator.clipboard.writeText(ph).then(() => {
                      setCopiedNumber(true);
                      window.setTimeout(() => setCopiedNumber(false), 2500);
                    }).catch(() => {});
                  }
                }}
              >
                {copiedNumber ? text('Copied', 'ನಕಲಿಸಲಾಗಿದೆ') : text('Copy number', 'ಸಂಖ್ಯೆ ನಕಲಿಸಿ')}
              </Button>
            </div>
          </div>

          {dialConfirmOpen && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
              <p style={{ fontSize: 13, margin: '0 0 8px' }}>
                {text(`Confirm opening your phone dialer for ${lastDecision.handoff.primary_contact.phone}? Opening the dialer does not mark your handoff complete.`, `${lastDecision.handoff.primary_contact.phone} ಗೆ ಡಯಲರ್ ತೆರೆಯಲು ದೃಢೀಕರಿಸಿ. ಡಯಲರ್ ತೆರೆಯುವುದರಿಂದ ಹಸ್ತಾಂತರ ಪೂರ್ಣಗೊಳ್ಳುವುದಿಲ್ಲ.`)}
              </p>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <a
                  className="button button--primary"
                  href={`tel:${lastDecision.handoff.primary_contact.phone.replace(/[^\d+]/g, '')}`}
                  onClick={() => {
                    setDialConfirmOpen(false);
                    setCallAttempted(true);
                    void reportOutcome('dialer_opened', 'primary');
                  }}
                >
                  <Phone size={15} /> {text('Open Phone Dialer', 'ಫೋನ್ ಡಯಲರ್ ತೆರೆಯಿರಿ')}
                </a>
                <Button type="button" variant="ghost" onClick={() => setDialConfirmOpen(false)}>
                  {text('Cancel', 'ರದ್ದುಮಾಡಿ')}
                </Button>
              </div>
            </div>
          )}

          {!callAttempted && (
            <div style={{ marginTop: 8 }}>
              <Button type="button" variant="ghost" onClick={() => setCallAttempted(true)}>
                {text('Already tried calling? Report outcome', 'ಈಗಾಗಲೇ ಕರೆ ಮಾಡಿದ್ದೀರಾ? ಫಲಿತಾಂಶ ತಿಳಿಸಿ')}
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div style={{ marginTop: 10 }}>
          <Notice tone="warning">
            {text('No designated primary healthcare contact is currently verified and available. Your case is saved in the care-team queue.', 'ಪ್ರಸ್ತುತ ಪರಿಶೀಲಿಸಿದ ಪ್ರಾಥಮಿಕ ಆರೋಗ್ಯ ಸಂಪರ್ಕ ಲಭ್ಯವಿಲ್ಲ. ನಿಮ್ಮ ಕೇಸ್ ತಂಡದ ಪಟ್ಟಿಯಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ.')}
          </Notice>
        </div>
      )}

      {callAttempted && (
        <div style={{ marginTop: 12, padding: 12, borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface)' }}>
          <strong style={{ fontSize: 13 }}>{text('Were you able to speak to the healthcare worker?', 'ನೀವು ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರೊಂದಿಗೆ ಮಾತನಾಡಲು ಸಾಧ್ಯವಾಯಿತೇ?')}</strong>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
            <Button type="button" variant={callOutcome === 'connected' ? 'primary' : 'secondary'} onClick={() => void reportOutcome('connected', 'primary')}>
              {text('Connected successfully', 'ಯಶಸ್ವಿಯಾಗಿ ಸಂಪರ್ಕಗೊಂಡಿದೆ')}
            </Button>
            <Button type="button" variant={callOutcome === 'unanswered' ? 'danger' : 'secondary'} onClick={() => void reportOutcome('unanswered', 'primary')}>
              {text('No answer / Unable to connect', 'ಉತ್ತರ ಇಲ್ಲ / ಸಂಪರ್ಕ ಸಾಧ್ಯವಾಗಲಿಲ್ಲ')}
            </Button>
            <Button type="button" variant="ghost" onClick={() => void reportOutcome('call_later', 'primary')}>
              {text('Call again later', 'ನಂತರ ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇನೆ')}
            </Button>
          </div>

          {callOutcome === 'unanswered' && (
            <div style={{ marginTop: 10, display: 'grid', gap: 8 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Button type="button" variant="secondary" onClick={() => void reportOutcome('callback_requested', 'primary')}>
                  {text('Request callback', 'ಕಾಲ್‌ಬ್ಯಾಕ್ ಕೇಳಿ')}
                </Button>
                {lastDecision.handoff?.secondary_contact && (
                  <a
                    className="button button--secondary"
                    href={`tel:${lastDecision.handoff.secondary_contact.phone.replace(/[^\d+]/g, '')}`}
                    onClick={() => void reportOutcome('dialer_opened', 'secondary')}
                  >
                    <Phone size={15} /> {text('Call secondary contact', 'ದ್ವಿತೀಯ ಸಂಪರ್ಕಕ್ಕೆ ಕರೆ ಮಾಡಿ')} ({lastDecision.handoff.secondary_contact.phone})
                  </a>
                )}
                {lastDecision.handoff?.tele_manas_number && (
                  <a className="button button--secondary" href={`tel:${lastDecision.handoff.tele_manas_number}`} onClick={() => void reportOutcome('dialer_opened', 'tele_manas')}>
                    <Phone size={15} /> {text('Tele-MANAS Mental Health (14416)', 'ಟೆಲಿ-ಮಾನಸ್ ಮಾನಸಿಕ ಸಹಾಯ (14416)')}
                  </a>
                )}
                <a className="button button--danger" href="tel:112" onClick={() => void reportOutcome('dialer_opened', 'emergency')}>
                  <Phone size={15} /> {text('Immediate Danger (112)', 'ತುರ್ತು ಅಪಾಯ (112)')}
                </a>
              </div>
            </div>
          )}

          {callOutcomeStatus && <p style={{ fontSize: 12, marginTop: 8 }}>{callOutcomeStatus}</p>}
        </div>
      )}
    </div>
  ) : null;

  return () => {
      mounted = false;
      lifecycleRef.current += 1;
      stopMic(true);
      stopAudio();
      void audioContextRef.current?.close();
    };
  }, []);

  const startSession = async () => {
    stopMic(); stopAudio(); setError(''); setLastDecision(null); setBusy(true); setLatencyHud(null);
    try {
      const response = await services.startVoice(language);
      window.sessionStorage.setItem(SESSION_ID, response.session_id);
      window.sessionStorage.setItem(GREETING_KEY, response.greeting);
      window.sessionStorage.setItem('maasaathi-voice-language', language);
      setSession(response);
      setTranscript([{ role: 'assistant', text: response.greeting, created_at: new Date().toISOString() }]);

      if (autoVoiceRef.current) {
        void speakStreamed(response.greeting, language);
      } else if (handsFreeRef.current) {
        window.setTimeout(() => void startListening(), 400);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to start a voice session.');
    } finally {
      setBusy(false);
    }
  };

  const endSession = () => {
    const finishedSessionId = session?.session_id;
    const hadTranscript = transcript.length > 0;
    const checkinToComplete = activeCheckinId;
    lifecycleRef.current += 1;
    stopMic(true);
    stopAudio();
    setBusy(false);
    setTranscribing(false);
    setSession(null);
    setTranscript([]);
    setDraft('');
    setLastDecision(null);
    setLatencyHud(null);
    setActiveCheckinId(null);
    window.sessionStorage.removeItem(SESSION_ID);
    window.sessionStorage.removeItem(GREETING_KEY);
    if (checkinToComplete && finishedSessionId && hadTranscript) {
      // Do not pass a fabricated note: backend checks meaningful participation (>= 2 mother turns after consent)
      // and records 'interrupted' (keeping SCHEDULED) if ended early.
      void services.completeBrowserCall(checkinToComplete, finishedSessionId).then(() => {
        void services.dueBrowserCalls().then(items => setDueCheckin(items[0] ?? null)).catch(() => {});
      }).catch(() => {});
    }
  };

  const blobVariant = speaking
    ? 'speaking'
    : busy || transcribing
    ? 'thinking'
    : listening || userSpeaking
    ? 'listening'
    : 'orbit';

  const blobColors = speaking
    ? { color1: '#c94b76', color2: '#8a6e9f' }
    : busy || transcribing
    ? { color1: '#a855f7', color2: '#ec4899' }
    : listening || userSpeaking
    ? { color1: '#10b981', color2: '#6366f1' }
    : { color1: '#d6a5b2', color2: '#8a6e9f' };

  const statusHeadline = session
    ? userSpeaking
      ? text('Listening to you…', 'ನಿಮ್ಮ ಮಾತು ಕೇಳುತ್ತಿದೆ…')
      : listening
      ? text('Speak anytime…', 'ಯಾವಾಗ ಬೇಕಾದರೂ ಮಾತನಾಡಿ…')
      : speaking
      ? text('MaaSaathi speaking…', 'ಮಾಸಾಥಿ ಮಾತನಾಡುತ್ತಿದೆ…')
      : transcribing
      ? text('Understanding your voice…', 'ನಿಮ್ಮ ಧ್ವನಿಯನ್ನು ಅರ್ಥಮಾಡಿಕೊಳ್ಳಲಾಗುತ್ತಿದೆ…')
      : busy
      ? text('Thinking…', 'ಯೋಚಿಸುತ್ತಿದೆ…')
      : text('Tap the orb to speak.', 'ಮಾತನಾಡಲು ಟ್ಯಾಪ್ ಮಾಡಿ.')
    : text('Tap to begin.', 'ಮಾತನಾಡಲು ಆರಂಭಿಸಿ.');

  const statusIconsBar = (
    <div className="voice-status-bar">
      <div className="voice-status-icons">
        <span
          className={`voice-icon-pill ${backendReady ? 'voice-icon-pill--ok' : backendReady === false ? 'voice-icon-pill--danger' : ''}`}
          title={backendReady === null ? 'Checking backend' : backendReady ? 'Backend connected' : 'Backend offline'}
          aria-label={backendReady === null ? 'Checking backend' : backendReady ? 'Backend connected' : 'Backend offline'}
        >
          {backendReady === false ? <WifiOff size={17} aria-hidden="true" /> : <Wifi size={17} aria-hidden="true" />}
        </span>
        <span
          className={`voice-icon-pill ${ollamaAvailable ? 'voice-icon-pill--ok' : ollamaAvailable === false ? 'voice-icon-pill--warn' : ''}`}
          title={ollamaAvailable === null ? 'Checking local model' : ollamaAvailable ? 'Local model ready' : 'Local model offline'}
          aria-label={ollamaAvailable === null ? 'Checking local model' : ollamaAvailable ? 'Local model ready' : 'Local model offline'}
        >
          <Cpu size={17} aria-hidden="true" />
        </span>
        <button
          type="button"
          className={`voice-icon-pill ${handsFree ? 'voice-icon-pill--active' : ''}`}
          title={handsFree ? text('VAD Hands-free: ON (click to switch)', 'VAD ಆನ್ ಆಗಿದೆ') : text('Manual Push-to-Talk (click for VAD)', 'ಹಸ್ತಚಾಲಿತ ಮೋಡ್')}
          aria-label={handsFree ? 'VAD Hands-free enabled' : 'Manual Push-to-Talk'}
          aria-pressed={handsFree}
          onClick={() => {
            const next = !handsFree;
            setHandsFree(next);
            if (!next && listening) stopMic(false);
            if (next && session && !listening && !isSpeakingRef.current) void startListening();
          }}
        >
          <Radio size={17} aria-hidden="true" />
        </button>
        <button
          type="button"
          className={`voice-icon-pill ${autoVoice ? 'voice-icon-pill--active' : ''}`}
          title={autoVoice ? text('Voice replies ON', 'ಧ್ವನಿ ಉತ್ತರ ಆನ್') : text('Voice replies muted', 'ಧ್ವನಿ ಮ್ಯೂಟ್')}
          aria-label={autoVoice ? 'Mute voice replies' : 'Unmute voice replies'}
          aria-pressed={autoVoice}
          onClick={() => {
            const enabled = autoVoiceRef.current;
            if (enabled) stopAudio();
            autoVoiceRef.current = !enabled;
            setAutoVoice(!enabled);
          }}
        >
          {autoVoice ? <Volume2 size={17} aria-hidden="true" /> : <VolumeX size={17} aria-hidden="true" />}
        </button>
      </div>
      <button
        type="button"
        className="voice-chat-toggle"
        aria-expanded={showChat}
        aria-label={showChat ? text('Voice view', 'ಧ್ವನಿ ವೀಕ್ಷಣೆ') : text('Open chat', 'ಚಾಟ್ ತೆರೆಯಿರಿ')}
        onClick={() => setShowChat(v => !v)}
      >
        <MessageSquare size={17} aria-hidden="true" />
        <span>{showChat ? text('Voice view', 'ಧ್ವನಿ') : text('Chat', 'ಚಾಟ್')}</span>
        {transcript.length > 0 && <span className="voice-chat-toggle__count">{transcript.length}</span>}
      </button>
    </div>
  );

  const handleBlobClick = () => {
    if (!session) {
      if (!busy && backendReady !== false) void startSession();
      return;
    }
    if (speaking) {
      stopAudio(true);
      return;
    }
    if (!busy && !transcribing) {
      toggleMic();
    }
  };

  const reportOutcome = async (outcome: 'dialer_opened' | 'connected' | 'unanswered' | 'call_later' | 'callback_requested', target: 'primary' | 'secondary' | 'tele_manas' | 'emergency' = 'primary') => {
    const cid = lastDecision?.case_id;
    if (!cid) return;
    try {
      const res = await services.reportCaseCallOutcome(cid, { outcome, target });
      if (outcome !== 'dialer_opened') {
        setCallOutcome(outcome);
      }
      if (outcome === 'connected') {
        setCallOutcomeStatus(text('Connected status recorded. A qualified professional will complete your assessment.', 'ಸಂಪರ್ಕ ದೃಢೀಕರಿಸಲಾಗಿದೆ. ವೃತ್ತಿಪರರು ಪರಿಶೀಲನೆಯನ್ನು ಪೂರ್ಣಗೊಳಿಸುತ್ತಾರೆ.'));
      } else if (outcome === 'unanswered') {
        setCallOutcomeStatus(text('Attempt recorded. Care coordinator queue has been updated; your case remains open.', 'ಪ್ರಯತ್ನ ದಾಖಲಾಗಿದೆ. ಆರೈಕೆ ಸಂಯೋಜಕರ ಪಟ್ಟಿಯನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ; ಕೇಸ್ ತೆರೆದಿದೆ.'));
      } else if (outcome === 'callback_requested') {
        setCallOutcomeStatus(text('Callback request saved in the care coordinator queue.', 'ಕಾಲ್‌ಬ್ಯಾಕ್ ವಿನಂತಿಯನ್ನು ಉಳಿಸಲಾಗಿದೆ.'));
      } else if (outcome === 'call_later') {
        setCallOutcomeStatus(text('Saved. Your support case remains open whenever you are ready to call.', 'ಉಳಿಸಲಾಗಿದೆ. ನೀವು ಕರೆ ಮಾಡಲು ಸಿದ್ಧರಾದಾಗ ನಿಮ್ಮ ಕೇಸ್ ತೆರೆದಿರುತ್ತದೆ.'));
      }
      if (res.status) {
        setCallOutcomeStatus(prev => prev ? `${prev} (${res.status})` : prev);
      }
    } catch {
      setError(text('Could not record call outcome.', 'ಕರೆ ಫಲಿತಾಂಶವನ್ನು ದಾಖಲಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ.'));
    }
  };

  const handoffCard = lastDecision?.case_id ? (
    <div className="card card--peach" style={{ marginTop: 14, textAlign: 'left' }} role="region" aria-label={text('Human support handoff', 'ಮಾನವ ಬೆಂಬಲ ಹಸ್ತಾಂತರ')}>
      <div className="card-header">
        <div>
          <Badge tone={lastDecision.decision === 'URGENT_ESCALATION' ? 'danger' : 'rose'}>
            {lastDecision.decision === 'URGENT_ESCALATION' ? text('Urgent human support', 'ತುರ್ತು ಮಾನವ ಬೆಂಬಲ') : text('Human support recommended', 'ಮಾನವ ಬೆಂಬಲ ಶಿಫಾರಸು')}
          </Badge>
          <h3 style={{ marginTop: 8 }}>{text('Case', 'ಕೇಸ್')}: {lastDecision.case_id}</h3>
        </div>
        <HeartHandshake size={22} color="var(--berry)" />
      </div>
      <p style={{ fontSize: 14, marginTop: 6 }}>
        {lastDecision.handoff?.explanation || text('Direct support from a qualified healthcare worker is recommended.', 'ಅರ್ಹ ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರ ನೇರ ಬೆಂಬಲವನ್ನು ಶಿಫಾರಸು ಮಾಡಲಾಗಿದೆ.')}
      </p>

      {(lastDecision.decision === 'URGENT_ESCALATION' || lastDecision.handoff?.priority === 'urgent') && (
        <div style={{ marginTop: 10 }}>
          <a className="button button--danger" href="tel:112" onClick={() => void reportOutcome('dialer_opened', 'emergency')}>
            <Phone size={16} /> {text('Emergency Help (Call 112 immediately)', 'ತುರ್ತು ಸಹಾಯ (ತಕ್ಷಣ 112 ಗೆ ಕರೆ ಮಾಡಿ)')}
          </a>
        </div>
      )}

      {lastDecision.handoff?.primary_contact ? (
        <div style={{ marginTop: 12, padding: 12, borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div>
              <strong>{lastDecision.handoff.primary_contact.name}</strong>
              <p className="muted" style={{ fontSize: 12, margin: '2px 0 0' }}>
                {lastDecision.handoff.primary_contact.role.replaceAll('_', ' ')} · {lastDecision.handoff.primary_contact.availability_status} · {lastDecision.handoff.primary_contact.phone}
              </p>
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <Button type="button" icon={<Phone size={15} />} onClick={() => setDialConfirmOpen(true)}>
                {text('Call Healthcare Worker', 'ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರಿಗೆ ಕರೆ ಮಾಡಿ')}
              </Button>
              <Button
                type="button"
                variant="secondary"
                icon={copiedNumber ? <Check size={15} /> : <Copy size={15} />}
                onClick={() => {
                  const ph = lastDecision.handoff?.primary_contact?.phone || '';
                  if (ph && navigator.clipboard) {
                    void navigator.clipboard.writeText(ph).then(() => {
                      setCopiedNumber(true);
                      window.setTimeout(() => setCopiedNumber(false), 2500);
                    }).catch(() => {});
                  }
                }}
              >
                {copiedNumber ? text('Copied', 'ನಕಲಿಸಲಾಗಿದೆ') : text('Copy number', 'ಸಂಖ್ಯೆ ನಕಲಿಸಿ')}
              </Button>
            </div>
          </div>

          {dialConfirmOpen && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
              <p style={{ fontSize: 13, margin: '0 0 8px' }}>
                {text(`Confirm opening your phone dialer for ${lastDecision.handoff.primary_contact.phone}? Opening the dialer does not mark your handoff complete.`, `${lastDecision.handoff.primary_contact.phone} ಗೆ ಡಯಲರ್ ತೆರೆಯಲು ದೃಢೀಕರಿಸಿ. ಡಯಲರ್ ತೆರೆಯುವುದರಿಂದ ಹಸ್ತಾಂತರ ಪೂರ್ಣಗೊಳ್ಳುವುದಿಲ್ಲ.`)}
              </p>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <a
                  className="button button--primary"
                  href={`tel:${lastDecision.handoff.primary_contact.phone.replace(/[^\d+]/g, '')}`}
                  onClick={() => {
                    setDialConfirmOpen(false);
                    setCallAttempted(true);
                    void reportOutcome('dialer_opened', 'primary');
                  }}
                >
                  <Phone size={15} /> {text('Open Phone Dialer', 'ಫೋನ್ ಡಯಲರ್ ತೆರೆಯಿರಿ')}
                </a>
                <Button type="button" variant="ghost" onClick={() => setDialConfirmOpen(false)}>
                  {text('Cancel', 'ರದ್ದುಮಾಡಿ')}
                </Button>
              </div>
            </div>
          )}

          {!callAttempted && (
            <div style={{ marginTop: 8 }}>
              <Button type="button" variant="ghost" onClick={() => setCallAttempted(true)}>
                {text('Already tried calling? Report outcome', 'ಈಗಾಗಲೇ ಕರೆ ಮಾಡಿದ್ದೀರಾ? ಫಲಿತಾಂಶ ತಿಳಿಸಿ')}
              </Button>
            </div>
          )}
        </div>
      ) : (
        <div style={{ marginTop: 10 }}>
          <Notice tone="warning">
            {text('No designated primary healthcare contact is currently verified and available. Your case is saved in the care-team queue.', 'ಪ್ರಸ್ತುತ ಪರಿಶೀಲಿಸಿದ ಪ್ರಾಥಮಿಕ ಆರೋಗ್ಯ ಸಂಪರ್ಕ ಲಭ್ಯವಿಲ್ಲ. ನಿಮ್ಮ ಕೇಸ್ ತಂಡದ ಪಟ್ಟಿಯಲ್ಲಿ ಉಳಿಸಲಾಗಿದೆ.')}
          </Notice>
        </div>
      )}

      {callAttempted && (
        <div style={{ marginTop: 12, padding: 12, borderRadius: 12, border: '1px solid var(--border)', background: 'var(--surface)' }}>
          <strong style={{ fontSize: 13 }}>{text('Were you able to speak to the healthcare worker?', 'ನೀವು ಆರೋಗ್ಯ ಕಾರ್ಯಕರ್ತರೊಂದಿಗೆ ಮಾತನಾಡಲು ಸಾಧ್ಯವಾಯಿತೇ?')}</strong>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
            <Button type="button" variant={callOutcome === 'connected' ? 'primary' : 'secondary'} onClick={() => void reportOutcome('connected', 'primary')}>
              {text('Connected successfully', 'ಯಶಸ್ವಿಯಾಗಿ ಸಂಪರ್ಕಗೊಂಡಿದೆ')}
            </Button>
            <Button type="button" variant={callOutcome === 'unanswered' ? 'danger' : 'secondary'} onClick={() => void reportOutcome('unanswered', 'primary')}>
              {text('No answer / Unable to connect', 'ಉತ್ತರ ಇಲ್ಲ / ಸಂಪರ್ಕ ಸಾಧ್ಯವಾಗಲಿಲ್ಲ')}
            </Button>
            <Button type="button" variant="ghost" onClick={() => void reportOutcome('call_later', 'primary')}>
              {text('Call again later', 'ನಂತರ ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇನೆ')}
            </Button>
          </div>

          {callOutcome === 'unanswered' && (
            <div style={{ marginTop: 10, display: 'grid', gap: 8 }}>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <Button type="button" variant="secondary" onClick={() => void reportOutcome('callback_requested', 'primary')}>
                  {text('Request callback', 'ಕಾಲ್‌ಬ್ಯಾಕ್ ಕೇಳಿ')}
                </Button>
                {lastDecision.handoff?.secondary_contact && (
                  <a
                    className="button button--secondary"
                    href={`tel:${lastDecision.handoff.secondary_contact.phone.replace(/[^\d+]/g, '')}`}
                    onClick={() => void reportOutcome('dialer_opened', 'secondary')}
                  >
                    <Phone size={15} /> {text('Call secondary contact', 'ದ್ವಿತೀಯ ಸಂಪರ್ಕಕ್ಕೆ ಕರೆ ಮಾಡಿ')} ({lastDecision.handoff.secondary_contact.phone})
                  </a>
                )}
                {lastDecision.handoff?.tele_manas_number && (
                  <a className="button button--secondary" href={`tel:${lastDecision.handoff.tele_manas_number}`} onClick={() => void reportOutcome('dialer_opened', 'tele_manas')}>
                    <Phone size={15} /> {text('Tele-MANAS Mental Health (14416)', 'ಟೆಲಿ-ಮಾನಸ್ ಮಾನಸಿಕ ಸಹಾಯ (14416)')}
                  </a>
                )}
                <a className="button button--danger" href="tel:112" onClick={() => void reportOutcome('dialer_opened', 'emergency')}>
                  <Phone size={15} /> {text('Immediate Danger (112)', 'ತುರ್ತು ಅಪಾಯ (112)')}
                </a>
              </div>
            </div>
          )}

          {callOutcomeStatus && <p style={{ fontSize: 12, marginTop: 8 }}>{callOutcomeStatus}</p>}
        </div>
      )}
    </div>
  ) : null;

  return (
    <WorkspaceShell>
      <PageTop
        backHref="/mother/home"
        eyebrow={text('Voice companion', 'ಧ್ವನಿ ಸಂಗಾತಿ')}
        title={text('A place to be heard.', 'ನಿಮ್ಮ ಮಾತು ಕೇಳುವ ಸ್ಥಳ.')}
      />

      {!session && dueCheckin && (
        <div className="card card--wash" style={{ marginBottom: 16 }}>
          <div className="card-header">
            <div>
              <Badge tone={dueCheckin.isDue ? 'rose' : 'neutral'}>{dueCheckin.isDue ? text('Scheduled check-in ready', 'ನಿಗದಿತ ಚೆಕ್-ಇನ್ ಸಿದ್ಧವಾಗಿದೆ') : text('Upcoming check-in', 'ಮುಂದಿನ ಚೆಕ್-ಇನ್')}</Badge>
              <h3 style={{ marginTop: 8 }}>{new Date(dueCheckin.scheduledFor).toLocaleString()}</h3>
              <p className="muted" style={{ fontSize: 13, margin: '4px 0 0' }}>{dueCheckin.notes}</p>
            </div>
          </div>
          <div className="call-stage__actions" style={{ marginTop: 12 }}>
            <Button onClick={() => {
              setActiveCheckinId(dueCheckin.id);
              void services.browserCallState(dueCheckin.id, 'invitation_accepted').catch(() => {});
              void startSession();
            }}>{text('Accept & start call', 'ಸ್ವೀಕರಿಸಿ ಮತ್ತು ಕರೆ ಆರಂಭಿಸಿ')}</Button>
            <Button variant="secondary" onClick={() => {
              const nextDay = new Date(Date.now() + 86400000).toISOString();
              void services.scheduleCheckin(nextDay, language === 'kn-IN' ? 'kn' : 'en').then(() => services.dueBrowserCalls().then(items => setDueCheckin(items[0] ?? null))).catch(() => {});
            }}>{text('Reschedule (+1 day)', 'ನಾಳೆಗೆ ಮುಂದೂಡಿ')}</Button>
            <Button variant="ghost" onClick={() => setDueCheckin(null)}>{text('Decline for now', 'ಈಗ ಬೇಡ')}</Button>
          </div>
        </div>
      )}

      {!showChat ? (
        <div className="voice-minimal-stage">
          {statusIconsBar}

          <AiAuroraBlob
            size={260}
            variant={blobVariant}
            color1={blobColors.color1}
            color2={blobColors.color2}
            isListening={Boolean(session && (listening || userSpeaking || speaking || busy || transcribing))}
            enableMouseInteraction={true}
            onMicClick={handleBlobClick}
          />

          <h2 style={{ margin: 0, fontSize: 'clamp(22px, 4vw, 30px)', color: 'var(--berry-dark)' }}>
            {statusHeadline}
          </h2>

          {bargeInNotice && (
            <Badge tone="peach">
              <Sparkles size={12} style={{ marginRight: 4, display: 'inline' }} />
              {text('Interrupted — Listening to you', 'ನಿಲ್ಲಿಸಲಾಗಿದೆ — ನಿಮ್ಮ ಮಾತು ಕೇಳುತ್ತಿದ್ದೇವೆ')}
            </Badge>
          )}

          {!session ? (
            <div className="form-grid" style={{ width: '100%', maxWidth: 320 }}>
              <SelectField
                label={text('Language', 'ಭಾಷೆ')}
                value={language}
                onChange={e => setLanguage(e.target.value as LanguageCode)}
              >
                <option value="en-IN">English</option>
                <option value="kn-IN">ಕನ್ನಡ</option>
              </SelectField>
              <Button type="button" onClick={() => void startSession()} disabled={busy || backendReady === false}>
                {busy ? text('Connecting…', 'ಸಂಪರ್ಕಿಸಲಾಗುತ್ತಿದೆ…') : text('Begin conversation', 'ಸಂಭಾಷಣೆ ಆರಂಭಿಸಿ')}
              </Button>
            </div>
          ) : (
            <div className="call-stage__actions">
              <Button
                variant={listening ? 'primary' : 'secondary'}
                onClick={toggleMic}
                disabled={busy || transcribing}
                icon={listening ? <MicOff size={16} /> : <Mic size={16} />}
              >
                {transcribing
                  ? text('Transcribing…', 'ಪಠ್ಯಗೊಳಿಸಲಾಗುತ್ತಿದೆ…')
                  : listening
                  ? text('Pause mic', 'ಮೈಕ್ ನಿಲ್ಲಿಸಿ')
                  : text('Start mic', 'ಮೈಕ್ ಆನ್ ಮಾಡಿ')}
              </Button>
              {speaking && (
                <Button variant="secondary" onClick={() => stopAudio(true)}>
                  {text('Interrupt', 'ನಿಲ್ಲಿಸಿ')}
                </Button>
              )}
              <Button variant="danger" onClick={endSession} icon={<PhoneOff size={16} />}>
                {text('End', 'ಮುಗಿಸಿ')}
              </Button>
            </div>
          )}

          {backendReady === false && (
            <Notice tone="danger">
              {text('Connection to MaaSaathi backend lost.', 'ಮಾಸಾಥಿ ಬ್ಯಾಕೆಂಡ್ ಸಂಪರ್ಕ ಕಡಿತಗೊಂಡಿದೆ.')}{' '}
              <Button variant="ghost" onClick={() => { void services.health().then(() => setBackendReady(true)).catch(() => setBackendReady(false)); }}>
                {text('Retry connection', 'ಮತ್ತೆ ಸಂಪರ್ಕಿಸಿ')}
              </Button>
            </Notice>
          )}
          {error && <Notice tone="danger">{error}</Notice>}
          {audioError && <Notice tone="warning">{audioError}</Notice>}
          {lastDecision?.decision === 'URGENT_ESCALATION' && (
            <Notice tone="danger">
              {text('Urgent concern. Seek immediate local medical help. This app has NOT contacted responders.',
                    'ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ ತಕ್ಷಣ ವೈದ್ಯಕೀಯ ಸಹಾಯ ಪಡೆಯಿರಿ. ಈ ಅಪ್ಲಿಕೇಶನ್ ತುರ್ತು ಸೇವೆಗೆ ಕರೆ ಮಾಡಿಲ್ಲ.')}
            </Notice>
          )}
          {handoffCard}
        </div>
      ) : (
      <div className="workspace-grid">
        <div className="grid-span-8">
          <div className="call-stage">
            {statusIconsBar}

            <div style={{ margin: '12px auto 0', display: 'flex', justifyContent: 'center' }}>
              <AiAuroraBlob
                size={220}
                variant={blobVariant}
                color1={blobColors.color1}
                color2={blobColors.color2}
                isListening={Boolean(session && (listening || userSpeaking || speaking || busy || transcribing))}
                enableMouseInteraction={true}
                onMicClick={handleBlobClick}
              />
            </div>

            <h2>{statusHeadline}</h2>

            {/* Latency Instrumentation HUD */}
            {latencyHud && (
              <div style={{ marginTop: 12, padding: '8px 14px', background: 'rgba(255, 255, 255, 0.12)', color: '#fff', border: '1px solid rgba(255, 255, 255, 0.18)', borderRadius: 8, fontSize: 13, display: 'inline-flex', gap: 14, flexWrap: 'wrap', justifyContent: 'center' }}>
                {latencyHud.ttfaMs && (
                  <span><strong>{text('First Audio (TTFA):', 'ಮೊದಲ ಧ್ವನಿ:')}</strong> {formatLatency(latencyHud.ttfaMs)}</span>
                )}
                {latencyHud.sttMs !== undefined && (
                  <span><strong>STT:</strong> {formatLatency(latencyHud.sttMs)}</span>
                )}
                {latencyHud.llmMs !== undefined && (
                  <span><strong>{text('Thinking:', 'ಯೋಚನೆ:')}</strong> {formatLatency(latencyHud.llmMs)}</span>
                )}
                {latencyHud.ttsMs !== undefined && (
                  <span><strong>TTS:</strong> {formatLatency(latencyHud.ttsMs)}</span>
                )}
              </div>
            )}

            {/* Barge-in Notice */}
            {bargeInNotice && (
              <div style={{ marginTop: 10 }}>
                <Badge tone="peach">
                  <Sparkles size={12} style={{ marginRight: 4, display: 'inline' }} />
                  {text('Interrupted — Listening to you', 'ನಿಲ್ಲಿಸಲಾಗಿದೆ — ನಿಮ್ಮ ಮಾತು ಕೇಳುತ್ತಿದ್ದೇವೆ')}
                </Badge>
              </div>
            )}

            {!session ? (
              <div className="form-grid" style={{ maxWidth: 340, margin: '22px auto 0' }}>
                <SelectField
                  label={text('Conversation language', 'ಸಂಭಾಷಣೆಯ ಭಾಷೆ')}
                  value={language}
                  onChange={e => setLanguage(e.target.value as LanguageCode)}
                >
                  <option value="en-IN">English</option>
                  <option value="kn-IN">ಕನ್ನಡ</option>
                </SelectField>
                <Button type="button" onClick={() => void startSession()} disabled={busy || backendReady === false}>
                  {busy ? 'Connecting…' : text('Begin conversation', 'ಸಂಭಾಷಣೆ ಆರಂಭಿಸಿ')}
                </Button>
              </div>
            ) : (
              <>
                <div className="call-stage__actions" style={{ marginTop: 16 }}>
                  {/* Mic toggle */}
                  <Button
                    variant={listening ? 'primary' : 'secondary'}
                    onClick={toggleMic}
                    disabled={busy || transcribing}
                    icon={listening ? <MicOff size={16} /> : <Mic size={16} />}
                  >
                    {transcribing
                      ? text('Transcribing…', 'ಪಠ್ಯಗೊಳಿಸಲಾಗುತ್ತಿದೆ…')
                      : listening
                      ? text('Pause mic', 'ಮೈಕ್ ನಿಲ್ಲಿಸಿ')
                      : text('Start listening', 'ಮೈಕ್ ಆನ್ ಮಾಡಿ')}
                  </Button>

                  {/* Hands-Free VAD Toggle */}
                  <Button
                    variant="ghost"
                    onClick={() => {
                      const next = !handsFree;
                      setHandsFree(next);
                      if (!next && listening) stopMic(false);
                      if (next && !listening && !isSpeakingRef.current) void startListening();
                    }}
                  >
                    {handsFree ? text('Switch to Push-to-Talk', 'ಹಸ್ತಚಾಲಿತಕ್ಕೆ ಬದಲಿಸಿ') : text('Switch to Hands-Free VAD', 'ಹ್ಯಾಂಡ್ಸ್-ಫ್ರೀ VAD ಗೆ ಬದಲಿಸಿ')}
                  </Button>

                  {/* Interrupt AI Button if speaking */}
                  {speaking && (
                    <Button variant="secondary" onClick={() => stopAudio(true)}>
                      {text('Interrupt MaaSaathi', 'ಮಾತು ನಿಲ್ಲಿಸಿ')}
                    </Button>
                  )}

                  {/* End Call */}
                  <Button variant="danger" onClick={endSession} icon={<PhoneOff size={16} />}>
                    {text('End here', 'ಇಲ್ಲಿ ಮುಗಿಸಿ')}
                  </Button>
                </div>

                {/* Text Message Fallback and Dictation Review */}
                <div className="form-grid" style={{ textAlign: 'left', marginTop: 16 }}>
                  <p className="call-stage__fine">
                    {text('Speak naturally with pause protection. MaaSaathi waits for natural speech completion before answering.',
                          'ನೈಸರ್ಗಿಕವಾಗಿ ಮಾತನಾಡಿ. ನೀವು ಮಾತು ಮುಗಿಸಿದ ನಂತರ ಮಾಸಾಥಿ ಉತ್ತರಿಸುತ್ತದೆ.')}
                  </p>
                  <label className="field">
                    <span className="field__label">{text('Type or dictate your message', 'ಸಂದೇಶವನ್ನು ಟೈಪ್ ಮಾಡಿ ಅಥವಾ ಹೇಳಿ')}</span>
                    <textarea
                      rows={3}
                      value={draft}
                      onChange={e => setDraft(e.target.value)}
                      placeholder={text('How are you feeling?', 'ನಿಮಗೆ ಹೇಗನಿಸುತ್ತಿದೆ?')}
                    />
                  </label>
                  <div className="call-stage__actions">
                    <Button
                      type="button"
                      onClick={() => void manualSend()}
                      disabled={busy || transcribing || !draft.trim()}
                      icon={<Send size={16} />}
                    >
                      {busy ? text('Thinking…', 'ಯೋಚಿಸುತ್ತಿದೆ…') : text('Send message', 'ಸಂದೇಶ ಕಳುಹಿಸಿ')}
                    </Button>
                    <Button
                      variant="secondary"
                      type="button"
                      onClick={() => void manualSend('I want to speak to a nurse')}
                      disabled={busy || transcribing}
                      icon={<HeartHandshake size={16} />}
                    >
                      {text('Ask for a person', 'ವ್ಯಕ್ತಿಯ ಸಹಾಯ ಕೇಳಿ')}
                    </Button>
                  </div>
                </div>
              </>
            )}

            {/* Notices & Escalation Alerts */}
            {error && <div style={{ marginTop: 15 }}><Notice tone="danger">{error}</Notice></div>}
            {audioError && <div style={{ marginTop: 15 }}><Notice tone="warning">{audioError}</Notice></div>}
            {lastDecision?.decision === 'URGENT_ESCALATION' && (
              <div style={{ marginTop: 15 }}>
                <Notice tone="danger">
                  {text('Urgent concern. Seek immediate local medical help. This app has NOT contacted responders.',
                        'ತುರ್ತು ಪರಿಸ್ಥಿತಿಯಲ್ಲಿ ತಕ್ಷಣ ವೈದ್ಯಕೀಯ ಸಹಾಯ ಪಡೆಯಿರಿ. ಈ ಅಪ್ಲಿಕೇಶನ್ ತುರ್ತು ಸೇವೆಗೆ ಕರೆ ಮಾಡಿಲ್ಲ.')}
                </Notice>
              </div>
            )}
            {handoffCard}
            {lastDecision?.decision_detail?.llm_status && (
              <p className="call-stage__fine" style={{ marginTop: 12 }}>
                {lastDecision.decision_detail.llm_status_message || lastDecision.decision_detail.llm_status}
              </p>
            )}
          </div>
        </div>

        {/* Transcript & Companion Controls Sidebar */}
        <div className="grid-span-4">
          <div className="card">
            <h3>{text('Conversation', 'ಸಂಭಾಷಣೆ')}</h3>
            <p style={{ fontSize: 12 }}>{text('Personal health companion', 'ವೈಯಕ್ತಿಕ ಆರೋಗ್ಯ ಒಡನಾಡಿ')}</p>
            <div className="voice-transcript" role="log" aria-live="polite">
              {transcript.length === 0 && (
                <p className="muted">{text('Your conversation will appear here after you begin.', 'ಸಂಭಾಷಣೆ ಆರಂಭಿಸಿದ ನಂತರ ಇಲ್ಲಿ ಕಾಣಿಸುತ್ತದೆ.')}</p>
              )}
              {transcript.map((m, i) => (
                <div className={`voice-message voice-message--${m.role}`} key={`${i}-${m.created_at}`}>
                  <strong>{m.role === 'mother' ? text('You', 'ನೀವು') : 'MaaSaathi AI'}</strong>
                  <p>{m.text}</p>
                </div>
              ))}
            </div>
            <div className="call-stage__actions" style={{ marginTop: 15 }}>
              <Button
                variant="ghost"
                onClick={() => {
                  const enabled = autoVoiceRef.current;
                  if (enabled) stopAudio();
                  autoVoiceRef.current = !enabled;
                  setAutoVoice(!enabled);
                }}
                icon={autoVoice ? <VolumeX size={15} /> : <Volume2 size={15} />}
              >
                {autoVoice ? text('Mute replies', 'ಧ್ವನಿ ಮ್ಯೂಟ್ ಮಾಡಿ') : text('Unmute replies', 'ಧ್ವನಿ ಆನ್ ಮಾಡಿ')}
              </Button>
              <a className="button button--secondary" href="/mother/support">
                <Play size={15} /> {text('Human support', 'ಮಾನವ ಬೆಂಬಲ')}
              </a>
            </div>
          </div>
        </div>
      </div>
      )}
    </WorkspaceShell>
  );
}
