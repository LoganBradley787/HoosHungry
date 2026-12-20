import { useState, useCallback, useRef, useEffect } from "react";
import { promptAPI } from "../api/promptEndpoints";
import { apiErrorMessage } from "../api/client";
import type { ChatMessage, MealSuggestion } from "../api/promptEndpoints";

interface UseChatOptions {
  initialMessages?: ChatMessage[];
  onMessageSent?: (message: ChatMessage) => void;
  onResponseReceived?: (message: ChatMessage) => void;
  onError?: (error: Error) => void;
  context?: Record<string, unknown>;
}

interface UseChatReturn {
  messages: ChatMessage[];
  isLoading: boolean;
  sendMessage: (content: string) => Promise<void>;
  applySuggestion: (suggestion: MealSuggestion) => Promise<void>;
  clearChat: () => Promise<void>;
  messagesEndRef: React.RefObject<HTMLDivElement | null>;
  addSystemMessage: (content: string) => void;
}

export function useChat(options: UseChatOptions = {}): UseChatReturn {
  const {
    initialMessages = [],
    onMessageSent,
    onResponseReceived,
    onError,
  } = options;

  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [isLoading, setIsLoading] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const historyLoadedRef = useRef(false);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    promptAPI.getHistory().then((history) => {
      if (history.length > 0 && !historyLoadedRef.current) {
        setMessages(history);
      }
    }).catch(() => {
      // silently ignore — user just starts with empty chat
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // run once on mount

  const generateId = useCallback((prefix: string) => {
    return `${prefix}-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
  }, []);

  const sendMessage = useCallback(
    async (content: string) => {
      if (!content.trim() || isLoading) return;

      const userMessage: ChatMessage = {
        id: generateId("user"),
        role: "user",
        content: content.trim(),
        timestamp: new Date(),
      };

      // Mark history as superseded so the async history load won't overwrite this
      historyLoadedRef.current = true;
      setMessages((prev) => [...prev, userMessage]);
      onMessageSent?.(userMessage);
      setIsLoading(true);

      try {
        const response = await promptAPI.sendMessage({
          message: content,
        });

        const assistantMessage: ChatMessage = {
          id: generateId("assistant"),
          role: "assistant",
          content: response.message,
          timestamp: new Date(),
          suggestions: response.suggestions,
        };

        setMessages((prev) => [...prev, assistantMessage]);
        onResponseReceived?.(assistantMessage);
      } catch (error: unknown) {
        console.error("Failed to send message:", error);
        onError?.(error as Error);

        const status =
          typeof error === "object" && error !== null && "response" in error
            ? (error as { response?: { status?: number } }).response?.status
            : undefined;

        // 402: usage limit. 503: CavBot is not set up on this server (for
        // example no ANTHROPIC_API_KEY), and the server says so in `error`.
        const notConfigured = status === 503 ? apiErrorMessage(error) : undefined;

        const errorContent =
          status === 402
            ? "You've used all your CavBot messages. Upgrade to premium for unlimited access."
            : notConfigured ?? "Sorry, I encountered an error. Please try again.";

        const errorMessage: ChatMessage = {
          id: generateId("error"),
          role: "assistant",
          content: errorContent,
          timestamp: new Date(),
        };
        setMessages((prev) => [...prev, errorMessage]);
      } finally {
        setIsLoading(false);
      }
    },
    [isLoading, generateId, onMessageSent, onResponseReceived, onError]
  );

  const applySuggestion = useCallback(
    async (suggestion: MealSuggestion) => {
      try {
        await promptAPI.applySuggestion(suggestion);

        const confirmMessage: ChatMessage = {
          id: generateId("confirm"),
          role: "assistant",
          content: `✓ Successfully ${
            suggestion.action === "add"
              ? "added"
              : suggestion.action === "remove"
              ? "removed"
              : "swapped"
          } "${suggestion.item_name}" ${
            suggestion.action === "add" ? "to" : "from"
          } your plan!`,
          timestamp: new Date(),
        };
        setMessages((prev) => [...prev, confirmMessage]);
      } catch (error) {
        console.error("Failed to apply suggestion:", error);
        onError?.(error as Error);
      }
    },
    [generateId, onError]
  );

  const clearChat = useCallback(async () => {
    try {
      await promptAPI.clearHistory();
      setMessages([]);
    } catch (error) {
      console.error("Failed to clear chat:", error);
      onError?.(error as Error);
    }
  }, [onError]);

  const addSystemMessage = useCallback(
    (content: string) => {
      const systemMessage: ChatMessage = {
        id: generateId("system"),
        role: "assistant",
        content,
        timestamp: new Date(),
      };
      setMessages((prev) => [...prev, systemMessage]);
    },
    [generateId]
  );

  return {
    messages,
    isLoading,
    sendMessage,
    applySuggestion,
    clearChat,
    messagesEndRef,
    addSystemMessage,
  };
}

export default useChat;
