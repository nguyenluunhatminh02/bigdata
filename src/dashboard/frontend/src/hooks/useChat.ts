import { useCallback, useState } from 'react';

export interface ChatMessage {
  id: string;
  text: string;
  sender: 'user' | 'bot';
  timestamp: number;
}

interface UseChatReturn {
  messages: ChatMessage[];
  isOpen: boolean;
  setIsOpen: (open: boolean) => void;
  sendMessage: (text: string) => void;
  clearMessages: () => void;
  isProcessing: boolean;
  processIncoming: (raw: string) => void;
}

let messageCounter = 0;

export function useChat(): UseChatReturn {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: '0',
      text: '👋 Chào bạn! Mình là bot phân tích dữ liệu.\nHỏi mình về sentiment hoặc gõ **crawl AI** để crawl dữ liệu!',
      sender: 'bot',
      timestamp: Date.now(),
    },
  ]);
  const [isOpen, setIsOpen] = useState(false);
  const [isProcessing, setIsProcessing] = useState(false);

  const addMessage = useCallback((text: string, sender: 'user' | 'bot') => {
    messageCounter++;
    const msg: ChatMessage = {
      id: `${sender}-${messageCounter}-${Date.now()}`,
      text,
      sender,
      timestamp: Date.now(),
    };
    setMessages((prev) => [...prev, msg]);
  }, []);

  const sendMessage = useCallback(
    (text: string) => {
      if (!text.trim()) return;
      addMessage(text, 'user');
    },
    [addMessage]
  );

  /**
   * Process incoming chat_response / crawl_update from the server.
   * Called by the WebSocket hook when a message arrives with type.
   */
  const processIncoming = useCallback(
    (raw: string) => {
      try {
        const data = JSON.parse(raw);
        if (data.type === 'chat_response' || data.type === 'crawl_update') {
          if (data.text) {
            addMessage(data.text, 'bot');
          }
          setIsProcessing(false);
        }
      } catch {
        // Not JSON or not a chat message — ignore
      }
    },
    [addMessage]
  );

  const clearMessages = useCallback(() => {
    setMessages([
      {
        id: '0',
        text: '👋 Chào bạn! Mình là bot phân tích dữ liệu.\nHỏi mình về sentiment hoặc gõ **crawl AI** để crawl dữ liệu!',
        sender: 'bot',
        timestamp: Date.now(),
      },
    ]);
  }, []);

  return {
    messages,
    isOpen,
    setIsOpen,
    sendMessage,
    clearMessages,
    isProcessing,
    processIncoming,
  };
}
