import type {
  ModelClient,
  ModelRequest,
  ModelResponse,
  ToolCall,
} from "../runtime/types.ts";

export class ScriptedModel implements ModelClient {
  readonly name = "scripted";
  responses: ModelResponse[];
  index = 0;

  constructor(responses: ModelResponse[]) {
    this.responses = [...responses];
  }

  async complete(_request: ModelRequest): Promise<ModelResponse> {
    const response = this.responses[this.index];
    this.index += 1;
    if (!response) {
      return { content: "脚本化模型已没有更多响应。", toolCalls: [] };
    }
    return response;
  }
}

export class HeuristicMockModel implements ModelClient {
  readonly name = "mock";
  callCounter = 0;

  async complete(request: ModelRequest): Promise<ModelResponse> {
    this.callCounter += 1;
    const last = request.messages.at(-1);
    const user = request.messages.find((message) => message.role === "user");
    const task = user?.content ?? "";

    if (last?.role === "tool") {
      return {
        content: `已完成工具调用，结果摘要：\n${last.content.slice(0, 1200)}`,
        toolCalls: [],
      };
    }

    if (last?.role === "assistant" && last.toolCalls?.length) {
      return {
        content: "工具执行完成，任务已收敛。",
        toolCalls: [],
      };
    }

    const pathMatch =
      task.match(/([\w./-]+\.(?:txt|md|json|ts|js|py))/) ??
      task.match(/([\w./-]+)/);
    const targetPath = pathMatch?.[1] ?? "xiaoba-demo.txt";

    if (/读取|read/i.test(task)) {
      return {
        content: "",
        toolCalls: [
          this.toolCall("read_file", { path: targetPath, startLine: 1, endLine: 120 }),
        ],
      };
    }

    if (/创建|写入|write/i.test(task)) {
      const contentMatch = task.match(/(?:内容|content)[:：]\s*(.+)$/i);
      return {
        content: "",
        toolCalls: [
          this.toolCall("write_file", {
            path: targetPath,
            content: contentMatch?.[1]?.trim() ?? `created by ${this.name}\n`,
          }),
        ],
      };
    }

    if (/搜索|grep/i.test(task)) {
      const pattern = task.match(/(?:搜索|grep)[:：]?\s*([^\s]+)/i)?.[1] ?? "TODO";
      return {
        content: "",
        toolCalls: [this.toolCall("grep", { pattern, maxResults: 50 })],
      };
    }

    return {
      content: "",
      toolCalls: [this.toolCall("glob", { pattern: "**/*", maxResults: 80 })],
    };
  }

  toolCall(name: string, args: Record<string, unknown>): ToolCall {
    return {
      id: `mock_call_${this.callCounter}_${name}`,
      name,
      arguments: args,
    };
  }
}
