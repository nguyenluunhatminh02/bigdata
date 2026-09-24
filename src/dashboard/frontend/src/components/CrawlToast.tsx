import { useEffect, useRef, useState } from 'react';
import { tokens } from '../theme/tokens';

interface CrawlToastProps {
  /** Raw crawl_response frame text the server sent back. */
  message: string | null;
  /** Set true while a crawl command is in flight (async crawl ack). */
  busy?: boolean;
  onDismiss: () => void;
}

const TONE = {
  ok: { icon: '🌐', color: tokens.colors.sentiment.positive },
  err: { icon: '⚠️', color: tokens.colors.accents.anomaly },
  info: { icon: '⏳', color: tokens.colors.accents.info },
} as const;

type Tone = keyof typeof TONE;

function toneOf(message: string): Tone {
  const s = message.toLowerCase();
  if (s.includes('❌') || s.includes('lỗi') || s.includes('thất bại') || s.includes('không thể')) return 'err';
  if (s.includes('⏳') || s.includes('đang')) return 'info';
  return 'ok';
}

/**
 * Auto-dismissing toast showing the last crawl result or error. The dismiss
 * timer lives in a ref (F6): a stale `onDismiss` closure can no longer leave
 * a timer armed forever, and the effect cleanup clears the newest one.
 */
export default function CrawlToast({ message, busy, onDismiss }: CrawlToastProps) {
  const [visible, setVisible] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!message) return;
    setVisible(true);
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      setVisible(false);
      onDismiss();
    }, 6000);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
      timerRef.current = null;
    };
  }, [message, onDismiss]);

  if (!visible || !message) return null;

  const tone = toneOf(message);
  const t = TONE[tone];
  const c = tokens.colors;

  return (
    <div
      className="crawl-toast"
      role="status"
      aria-live="polite"
      style={{
        borderLeft: `4px solid ${t.color}`,
        color: c.text.ink,
      }}
    >
      <span className="toast-icon" aria-hidden>
        {t.icon}
      </span>
      <span className="toast-msg">{message}</span>
      {busy && (
        <span
          style={{
            alignSelf: 'center',
            color: c.accents.info,
            fontSize: tokens.font.size.caption,
            animation: 'spin 1s linear infinite',
            display: 'inline-block',
          }}
          aria-hidden
        >
          ⟳
        </span>
      )}
      <button
        type="button"
        className="toast-dismiss"
        onClick={() => {
          setVisible(false);
          onDismiss();
        }}
        aria-label="Đóng"
      >
        ✕
      </button>
    </div>
  );
}