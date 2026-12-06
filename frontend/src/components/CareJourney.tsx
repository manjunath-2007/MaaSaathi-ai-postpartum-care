import { useEffect, useRef, useState } from 'react';
import { HeartHandshake, MessageCircleHeart, Sprout } from 'lucide-react';
import { useI18n } from '../i18n';

const stages = [
  {
    icon: Sprout,
    title: ['Begin gently', 'ಮೃದುವಾಗಿ ಆರಂಭಿಸಿ'],
    body: ['Choose what feels comfortable today. Your first step can be small.', 'ಇಂದು ಆರಾಮವೆನಿಸುವುದನ್ನು ಆರಿಸಿ. ನಿಮ್ಮ ಮೊದಲ ಹೆಜ್ಜೆ ಚಿಕ್ಕದಾಗಿರಬಹುದು.'],
  },
  {
    icon: MessageCircleHeart,
    title: ['Make room for your story', 'ನಿಮ್ಮ ಕಥೆಗೆ ಜಾಗ ಮಾಡಿಕೊಳ್ಳಿ'],
    body: ['Talk, reflect, or add a report only when you are ready.', 'ನೀವು ಸಿದ್ಧರಾದಾಗ ಮಾತ್ರ ಮಾತನಾಡಿ, ಆಲೋಚಿಸಿ ಅಥವಾ ವರದಿ ಸೇರಿಸಿ.'],
  },
  {
    icon: HeartHandshake,
    title: ['Find the right support', 'ಸರಿಯಾದ ಬೆಂಬಲ ಕಂಡುಕೊಳ್ಳಿ'],
    body: ['When more is needed, a human care pathway can be part of the next step.', 'ಹೆಚ್ಚಿನ ನೆರವು ಬೇಕಾದರೆ, ಮುಂದಿನ ಹೆಜ್ಜೆಯಲ್ಲಿ ಮಾನವ ಆರೈಕೆಯೂ ಇರಬಹುದು.'],
  },
] as const;

export function CareJourney() {
  const { text } = useI18n();
  const sectionRef = useRef<HTMLElement>(null);
  const [started, setStarted] = useState(false);
  const [visibleStages, setVisibleStages] = useState<number[]>([]);

  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion || !('IntersectionObserver' in window)) {
      setStarted(true);
      setVisibleStages([0, 1, 2]);
      return;
    }

    const pathObserver = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setStarted(true);
        pathObserver.disconnect();
      }
    }, { threshold: 0.24 });
    pathObserver.observe(section);

    const stepObservers = Array.from(section.querySelectorAll<HTMLElement>('[data-journey-stage]')).map((node, index) => {
      const observer = new IntersectionObserver(([entry]) => {
        if (entry.isIntersecting) {
          setVisibleStages((current) => current.includes(index) ? current : [...current, index]);
          observer.disconnect();
        }
      }, { threshold: 0.28, rootMargin: '0px 0px -4% 0px' });
      observer.observe(node);
      return observer;
    });

    return () => {
      pathObserver.disconnect();
      stepObservers.forEach((observer) => observer.disconnect());
    };
  }, []);

  return (
    <section id="care-journey" ref={sectionRef} className={`care-journey ${started ? 'care-journey--started' : ''}`} aria-labelledby="care-journey-title">
      <div className="container">
        <div className="care-journey__heading">
          <span className="eyebrow">{text('A little at a time', 'ಸ್ವಲ್ಪ ಸ್ವಲ್ಪವಾಗಿ')}</span>
          <h2 id="care-journey-title">{text('Care can grow around you.', 'ಆರೈಕೆ ನಿಮ್ಮೊಂದಿಗೆ ಬೆಳೆಯಬಹುದು.')}</h2>
        </div>
        <div className="care-journey__body">
          <div className="care-journey__illustration" aria-hidden="true">
            <svg viewBox="0 0 240 420" role="presentation">
              <path className="care-journey__stem" d="M120 400 C119 340 121 283 120 221 C119 174 119 124 120 69" />
              <path className="care-journey__branch" d="M120 307 C91 285 77 256 74 220 M120 260 C147 241 164 213 166 182 M120 201 C96 182 88 161 91 136 M120 151 C142 137 149 117 148 95" />
              <g className="care-journey__leaves">
                <path d="M75 221 C49 214 42 194 47 177 C68 181 81 197 75 221Z" />
                <path d="M78 257 C54 249 47 234 50 218 C70 221 83 236 78 257Z" />
                <path d="M165 183 C188 176 198 159 195 142 C176 145 162 160 165 183Z" />
                <path d="M91 137 C69 130 62 113 66 98 C85 101 97 116 91 137Z" />
                <path d="M148 96 C168 89 175 72 170 57 C153 61 141 77 148 96Z" />
                <path d="M119 72 C99 57 101 37 116 24 C131 36 136 56 119 72Z" />
              </g>
              <path className="care-journey__ground" d="M61 402 Q120 390 179 402" />
              <circle className="care-journey__seed" cx="120" cy="397" r="8" />
            </svg>
          </div>
          <div className="care-journey__steps">
            {stages.map((stage, index) => {
              const Icon = stage.icon;
              return (
                <article key={stage.title[0]} data-journey-stage className={`care-journey__step ${visibleStages.includes(index) ? 'is-visible' : ''}`}>
                  <span className="care-journey__step-icon"><Icon size={21} strokeWidth={1.8} /></span>
                  <div className="care-journey__step-copy">
                    <h3>{text(stage.title[0], stage.title[1])}</h3>
                    <p>{text(stage.body[0], stage.body[1])}</p>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
