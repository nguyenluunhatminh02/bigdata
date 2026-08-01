import { useState, useRef, useEffect, useCallback } from 'react';
import type { ChatMessage } from '../hooks/useChat';

interface ChatBotProps {
  messages: ChatMessage[];
  isOpen: boolean;
  onToggle: () => void;
  /** Called locally to add 'user' message to chat list */
  onSend: (text: string) => void;
  /** Callback: send text to server via WebSocket */
  sendToServer: (text: string) => void;
  onClear: () => void;
  isProcessing: boolean;
}

export default function ChatBot({
  messages,
  isOpen,
  onToggle,
  onSend,
  sendToServer,
  onClear,
  isProcessing,
}: ChatBotProps) {
  const [input, setInput] = useState('');
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  // Auto-scroll to bottom
  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [messages]);

  // Focus input when opened
  useEffect(() => {
    if (isOpen && inputRef.current) {
      inputRef.current.focus();
    }
  }, [isOpen]);

  const handleSubmit = useCallback(
    (e: React.FormEvent) => {
      e.preventDefault();
      const text = input.trim();
      if (!text || isProcessing) return;
      setInput('');
      onSend(text);
      sendToServer(text);
    },
    [input, isProcessing, onSend, sendToServer]
  );

  const formatText = (text: string): React.ReactNode[] => {
    const lines = text.split('\n');
    return lines.map((line, i) => {
      // Bold: **text**
      const parts = line.split(/(\*\*.*?\*\*)/g);
      const nodes = parts.map((part, j) => {
        if (part.startsWith('**') && part.endsWith('**')) {
          return <strong key={j}>{part.slice(2, -2)}</strong>;
        }
        // Inline code: `text`
        if (part.startsWith('`') && part.endsWith('`')) {
          return (
            <code key={j} className="chat-code">
              {part.slice(1, -1)}
            </code>
          );
        }
        // Emoji bar charts
        if (/^[▁▂▃▄▅▆▇█░]{2,}$/.test(part.trim())) {
          return (
            <span key={j} className="chat-bar">
              {part}
            </span>
          );
        }
        return part;
      });
      return (
        <span key={i}>
          {nodes}
          {i < lines.length - 1 && <br />}
        </span>
      );
    });
  };

  return (
    <>
      {/* Chat bubble button */}
      <button className="chat-fab" onClick={onToggle} title="Chatbot">
        {isOpen ? (
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <line x1="18" y1="6" x2="6" y2="18" />
            <line x1="6" y1="6" x2="18" y2="18" />
          </svg>
        ) : (
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
        )}
      </button>

      {/* Chat window */}
      {isOpen && (
        <div className="chat-window">
          <div className="chat-header">
            <span>
              <span className="chat-bot-avatar">🤖</span>
              Sentiment Bot
            </span>
            <div className="chat-header-actions">
              <button className="chat-clear-btn" onClick={onClear} title="Clear">
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <polyline points="3 6 5 6 21 6" />
                  <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
                </svg>
              </button>
            </div>
          </div>

          <div className="chat-messages" ref={listRef}>
            {messages.map((msg) => (
              <div key={msg.id} className={`chat-msg ${msg.sender}`}>
                {msg.sender === 'bot' && <span className="chat-avatar">🤖</span>}
                <div className={`chat-bubble ${msg.sender}`}>
                  {formatText(msg.text)}
                </div>
              </div>
            ))}
            {isProcessing && (
              <div className="chat-msg bot">
                <span className="chat-avatar">🤖</span>
                <div className="chat-bubble bot">
                  <span className="chat-dots">
                    <span>.</span>
                    <span>.</span>
                    <span>.</span>
                  </span>
                </div>
              </div>
            )}
          </div>

          <form className="chat-input-area" onSubmit={handleSubmit}>
            <input
              ref={inputRef}
              type="text"
              className="chat-input"
              placeholder="Hỏi về sentiment, hoặc crawl web..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={isProcessing}
            />
            <button
              type="submit"
              className="chat-send-btn"
              disabled={!input.trim() || isProcessing}
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <line x1="22" y1="2" x2="11" y2="13" />
                <polygon points="22 2 15 22 11 13 2 9 22 2" />
              </svg>
            </button>
          </form>
        </div>
      )}

      <style>{`
        .chat-fab {
          position: fixed;
          bottom: 24px;
          right: 24px;
          z-index: 9999;
          width: 56px;
          height: 56px;
          border-radius: 50%;
          border: none;
          background: linear-gradient(135deg, #3b82f6, #2563eb);
          color: white;
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
          box-shadow: 0 4px 20px rgba(59, 130, 246, 0.4);
          transition: all 0.2s;
        }
        .chat-fab:hover {
          transform: scale(1.1);
          box-shadow: 0 6px 24px rgba(59, 130, 246, 0.5);
        }
        .chat-window {
          position: fixed;
          bottom: 92px;
          right: 24px;
          z-index: 9998;
          width: 380px;
          height: 520px;
          background: #0f172a;
          border: 1px solid #1e293b;
          border-radius: 16px;
          display: flex;
          flex-direction: column;
          box-shadow: 0 8px 40px rgba(0, 0, 0, 0.5);
          overflow: hidden;
          animation: fadeIn 0.2s ease;
        }
        @keyframes fadeIn {
          from { opacity: 0; transform: translateY(10px); }
          to { opacity: 1; transform: translateY(0); }
        }
        .chat-header {
          padding: 14px 16px;
          background: #1e293b;
          border-bottom: 1px solid #334155;
          display: flex;
          justify-content: space-between;
          align-items: center;
          font-weight: 600;
          font-size: 14px;
          color: #e2e8f0;
        }
        .chat-bot-avatar { margin-right: 8px; }
        .chat-header-actions { display: flex; gap: 8px; }
        .chat-clear-btn {
          background: none;
          border: none;
          color: #64748b;
          cursor: pointer;
          padding: 4px;
          border-radius: 4px;
          display: flex;
          align-items: center;
        }
        .chat-clear-btn:hover { color: #f87171; background: #1e293b; }
        .chat-messages {
          flex: 1;
          overflow-y: auto;
          padding: 12px;
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .chat-messages::-webkit-scrollbar { width: 4px; }
        .chat-messages::-webkit-scrollbar-thumb { background: #334155; border-radius: 2px; }
        .chat-msg {
          display: flex;
          gap: 8px;
          align-items: flex-start;
          max-width: 100%;
        }
        .chat-msg.user {
          justify-content: flex-end;
        }
        .chat-avatar {
          font-size: 20px;
          flex-shrink: 0;
          margin-top: 4px;
        }
        .chat-bubble {
          padding: 10px 14px;
          border-radius: 12px;
          font-size: 13px;
          line-height: 1.5;
          word-break: break-word;
          max-width: 85%;
        }
        .chat-bubble.bot {
          background: #1e293b;
          color: #e2e8f0;
          border: 1px solid #334155;
        }
        .chat-bubble.user {
          background: #2563eb;
          color: white;
          border: 1px solid #3b82f6;
        }
        .chat-bubble strong { color: #60a5fa; }
        .chat-code {
          background: #0f172a;
          padding: 1px 6px;
          border-radius: 4px;
          font-size: 12px;
          color: #a5b4fc;
        }
        .chat-dots span {
          animation: dotPulse 1.4s infinite;
          font-size: 18px;
          line-height: 1;
        }
        .chat-dots span:nth-child(2) { animation-delay: 0.2s; }
        .chat-dots span:nth-child(3) { animation-delay: 0.4s; }
        @keyframes dotPulse {
          0%, 60%, 100% { opacity: 0.3; }
          30% { opacity: 1; }
        }
        .chat-input-area {
          display: flex;
          gap: 8px;
          padding: 12px;
          border-top: 1px solid #1e293b;
          background: #0f172a;
        }
        .chat-input {
          flex: 1;
          padding: 10px 14px;
          border: 1px solid #334155;
          border-radius: 10px;
          background: #1e293b;
          color: #e2e8f0;
          font-size: 13px;
          outline: none;
        }
        .chat-input:focus { border-color: #3b82f6; }
        .chat-input::placeholder { color: #64748b; }
        .chat-input:disabled { opacity: 0.5; }
        .chat-send-btn {
          width: 40px;
          height: 40px;
          border-radius: 10px;
          border: none;
          background: #2563eb;
          color: white;
          cursor: pointer;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          transition: background 0.15s;
        }
        .chat-send-btn:hover:not(:disabled) { background: #3b82f6; }
        .chat-send-btn:disabled { opacity: 0.4; cursor: not-allowed; }
      `}</style>
    </>
  );
}
