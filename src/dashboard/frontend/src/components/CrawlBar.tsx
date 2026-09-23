import { useCallback, useState } from 'react';

interface CrawlBarProps {
  onSend: (command: string) => void;
  isConnected: boolean;
  busy?: boolean;
}

/**
 * Crawl command bar — flat input + accent button. Sends
 * `{"type":"crawl","command":...}` over WS; ack shows in CrawlToast.
 */
export default function CrawlBar({ onSend, isConnected, busy }: CrawlBarProps) {
  const [input, setInput] = useState('');

  const submit = useCallback(() => {
    const cmd = input.trim();
    if (!cmd || !isConnected || busy) return;
    onSend(cmd);
    setInput('');
  }, [input, isConnected, busy, onSend]);

  return (
    <div className="crawl-bar">
      <input
        type="text"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={(e) => e.key === 'Enter' && submit()}
        placeholder="crawl AI 3 bài — lệnh ingest..."
        aria-label="Crawl command"
        disabled={!isConnected}
      />
      <button type="button" onClick={submit} disabled={!isConnected || busy || !input.trim()} className="btn-crawl">
        {busy ? 'Crawling…' : 'Crawl'}
      </button>
    </div>
  );
}
