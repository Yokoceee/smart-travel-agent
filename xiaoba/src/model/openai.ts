import type {
  ChatMessage,
  ModelClient,
  ModelRequest,
  ModelResponse,
  ToolCall,
} from "../runtime/types.ts";

function encodeMessage(message: ChatMessage): Record<string, unknown> {
  if (message.role === "tool") {
    return {
      role: "tool",
      tool_call_id: message.toolCallId,
      content: message.content,
    };
  }
  if (message.role === "assistant" && message.toolCalls?.length) {
    return {
      role: "assistant",
      content: message.content || null,
      tool_calls: message.toolCalls.map((call) => ({
        id: call.id,
        type: "function",
        function: {
          name: call.name,
          arguments: JSON.stringify(call.arguments),
        },
      })),
    };
  }
  return { role: message.role, content: message.content };
}

function decodeToolCalls(raw: unknown): ToolCall[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((item, index) => {
    const value = item as {
      id?: string;
      function?: { name?: string; arguments?: string | Record<string, unknown> };
    };
    let args: Record<string, unknown> = {};
    const argumentsValue = value.function?.arguments;
    if (typeof argumentsValue === "string") {
      try {
        args = JSON.parse(argumentsValue) as Record<string, unknown>;
      } catch {
        args = {};
      }
    } else if (argumentsValue && typeof argumentsValue === "object") {
      args = argumentsValue;
    }
    return {
      id: value.id ?? `call_${index}`,
      name: value.function?.name ?? "unknown",
      arguments: args,
    };
  });
}

export class OpenAICompatibleModel implements ModelClient {
  readonly name = "openai-compatible";
  apiKey: string;
  baseUrl: string;
  model: string;

  constructor(options: {
    apiKey?: string;
    baseUrl?: string;
    model?: string;
  } = {}) {
    this.apiKey = options.apiKey ?? process.env.OPENAI_API_KEY ?? "";
    this.baseUrl = (
      options.baseUrl ??
      process.env.OPENAI_BASE_URL ??
      "https://api.openai.com/v1"
    ).replace(/\/+$/, "");
    this.model = options.model ?? process.env.MODEL_NAME ?? "gpt-4.1-mini";
    if (!this.apiKey) {
      throw new Error(
        "缺少 OPENAI_API_KEY。可设置兼容 OpenAI 的 DeepSeek/Qwen API Key，或使用 XIAOBA_MODEL=mock。",
      );
    }
  }

  async complete(request: ModelRequest): Promise<ModelResponse> {
    const body = {
      model: request.model ?? this.model,
      messages: request.messages.map(encodeMessage),
      tools: request.tools.map((tool) => ({
        type: "function",
        function: {
          name: tool.name,
          description: tool.description,
          parameters: tool.parameters,
        },
      })),
      tool_choice: "auto",
      temperature: request.temperature ?? 0.1,
    };

    const response = await fetch(`${this.baseUrl}/chat/completions`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${this.apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
      signal: request.signal,
    });

    if (!response.ok) {
      const text = await response.text();
      throw new Error(`模型请求失败 (${response.status}): ${text.slice(0, 1200)}`);
    }

    const data = (await response.json()) as {
      choices?: Array<{
        message?: {
          content?: string | null;
          tool_calls?: unknown;
        };
      }>;
      usage?: {
        prompt_tokens?: number;
        completion_tokens?: number;
      };
    };
    const message = data.choices?.[0]?.message;
    return {
      content: message?.content ?? "",
      toolCalls: decodeToolCalls(message?.tool_calls),
      usage: {
        inputTokens: data.usage?.prompt_tokens,
        outputTokens: data.usage?.completion_tokens,
      },
    };
  }
}
