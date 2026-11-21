import { apiGet, apiPost } from "./client";

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface ChatbotStatus {
  enabled: boolean;
  provider: string | null;
}

export interface ChatbotReply {
  reply: string;
  out_of_scope: boolean;
  tools_used: string[];
  guide_sections: string[];
}

export function getChatbotStatus(): Promise<ChatbotStatus> {
  return apiGet<ChatbotStatus>("/api/v1/chatbot/status");
}

export function sendChatbotMessage(messages: ChatTurn[], locale: "vi" | "en"): Promise<ChatbotReply> {
  return apiPost<ChatbotReply, { messages: ChatTurn[]; locale: "vi" | "en" }>(
    "/api/v1/chatbot/messages",
    { messages, locale },
  );
}
