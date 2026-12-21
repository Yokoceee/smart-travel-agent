export type ToolPermission = "read" | "write" | "shell" | "dangerous";

export type JsonSchema = {
  type?: string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  enum?: unknown[];
  default?: unknown;
  [key: string]: unknown;
};

export interface ToolDefinition {
  name: string;
  description: string;
  parameters: JsonSchema;
  permission: ToolPermission;
  mutatesWorkspace?: boolean;
}

export interface ToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResult {
  ok: boolean;
  content: string;
  metadata?: Record<string, unknown>;
}

export interface ModelTool {
  name: string;
  description: string;
  parameters: JsonSchema;
}

export interface ChatMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  toolCallId?: string;
  toolCalls?: ToolCall[];
}

export interface ModelRequest {
  model?: string;
  messages: ChatMessage[];
  tools: ModelTool[];
  temperature?: number;
  signal?: AbortSignal;
}

export interface ModelResponse {
  content: string;
  toolCalls: ToolCall[];
  usage?: {
    inputTokens?: number;
    outputTokens?: number;
  };
}

export interface ModelClient {
  readonly name: string;
  complete(request: ModelRequest): Promise<ModelResponse>;
}

export interface ToolExecutionContext {
  workspace: string;
  permissions: Set<ToolPermission>;
  runId: string;
  sessionId: string;
  allowDangerous: boolean;
  beforeWrite?: (absolutePath: string) => Promise<void>;
  signal?: AbortSignal;
}

export interface RegisteredTool {
  definition: ToolDefinition;
  execute(
    args: Record<string, unknown>,
    context: ToolExecutionContext,
  ): Promise<ToolResult>;
}

export interface RoleDefinition {
  id: string;
  name: string;
  description: string;
  systemPrompt: string;
  allowedTools: string[];
  permissions: ToolPermission[];
  allowSubagents?: boolean;
  maxSteps?: number;
}

export interface SkillDefinition {
  name: string;
  description: string;
  version: string;
  path: string;
  body: string;
  triggers: string[];
  allowedRoles: string[];
  allowedTools: string[];
  permissions: ToolPermission[];
  metadata: Record<string, string>;
}

export type RuntimeStatus =
  | "idle"
  | "thinking"
  | "acting"
  | "observing"
  | "verifying"
  | "recovering"
  | "completed"
  | "failed";

export interface RuntimeConfig {
  workspace: string;
  task: string;
  roleId?: string;
  sessionId?: string;
  runId?: string;
  model?: ModelClient;
  modelFactory?: () => ModelClient;
  modelName?: string;
  maxSteps?: number;
  allowDangerous?: boolean;
  rootDir?: string;
  parentRunId?: string;
  parentSessionId?: string;
  isSubagent?: boolean;
  verifierCommands?: string[];
  rollbackOnFailure?: boolean;
}

export interface RunResult {
  runId: string;
  sessionId: string;
  roleId: string;
  status: RuntimeStatus;
  answer: string;
  workspace: string;
  selectedSkills: string[];
  changedFiles: string[];
  steps: number;
  verificationPassed: boolean;
  error?: string;
  tracePath: string;
}
