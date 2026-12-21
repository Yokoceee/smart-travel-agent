import type {
  JsonSchema,
  ModelTool,
  RegisteredTool,
  ToolExecutionContext,
  ToolPermission,
  ToolResult,
} from "./types.ts";

function validateValue(schema: JsonSchema, value: unknown, path: string): void {
  if (schema.type === "string" && typeof value !== "string") {
    throw new Error(`${path} 必须是 string`);
  }
  if (schema.type === "number" && typeof value !== "number") {
    throw new Error(`${path} 必须是 number`);
  }
  if (schema.type === "integer" && !Number.isInteger(value)) {
    throw new Error(`${path} 必须是 integer`);
  }
  if (schema.type === "boolean" && typeof value !== "boolean") {
    throw new Error(`${path} 必须是 boolean`);
  }
  if (
    schema.type === "array" &&
    (!Array.isArray(value) || (schema.items && value.some((item) => {
      try {
        validateValue(schema.items as JsonSchema, item, path);
        return false;
      } catch {
        return true;
      }
    })))
  ) {
    throw new Error(`${path} 必须是合法的 array`);
  }
}

export function validateToolArguments(
  schema: JsonSchema,
  args: Record<string, unknown>,
): void {
  if (
    schema.type &&
    schema.type !== "object" &&
    schema.type !== "any"
  ) {
    throw new Error("工具参数 Schema 顶层必须是 object");
  }
  for (const required of schema.required ?? []) {
    if (!(required in args) || args[required] === undefined) {
      throw new Error(`缺少必填参数: ${required}`);
    }
  }
  for (const [key, value] of Object.entries(args)) {
    const child = schema.properties?.[key];
    if (child) validateValue(child, value, key);
  }
}

export class ToolManager {
  tools = new Map<string, RegisteredTool>();

  register(tool: RegisteredTool): this {
    if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(tool.definition.name)) {
      throw new Error(`非法工具名: ${tool.definition.name}`);
    }
    if (this.tools.has(tool.definition.name)) {
      throw new Error(`工具已注册: ${tool.definition.name}`);
    }
    this.tools.set(tool.definition.name, tool);
    return this;
  }

  has(name: string): boolean {
    return this.tools.has(name);
  }

  names(): string[] {
    return [...this.tools.keys()].sort();
  }

  get(name: string): RegisteredTool | undefined {
    return this.tools.get(name);
  }

  modelTools(allowedTools?: string[]): ModelTool[] {
    const allowed = allowedTools ? new Set(allowedTools) : undefined;
    return [...this.tools.values()]
      .filter((tool) => !allowed || allowed.has(tool.definition.name))
      .map((tool) => ({
        name: tool.definition.name,
        description: tool.definition.description,
        parameters: tool.definition.parameters,
      }));
  }

  async execute(
    name: string,
    args: Record<string, unknown>,
    context: ToolExecutionContext,
  ): Promise<ToolResult> {
    const tool = this.tools.get(name);
    if (!tool) {
      return { ok: false, content: `ERROR: 未知工具 ${name}` };
    }
    const permission = tool.definition.permission;
    if (!context.permissions.has(permission)) {
      return {
        ok: false,
        content: `ERROR: 权限不足，工具 ${name} 需要 ${permission} 权限`,
      };
    }
    if (permission === "dangerous" && !context.allowDangerous) {
      return {
        ok: false,
        content: `ERROR: 危险操作已拦截，工具 ${name} 需要 allowDangerous=true`,
      };
    }
    try {
      validateToolArguments(tool.definition.parameters, args);
      return await tool.execute(args, context);
    } catch (error) {
      return {
        ok: false,
        content: `ERROR: ${error instanceof Error ? error.message : String(error)}`,
      };
    }
  }

  permissionsFor(toolNames: string[]): ToolPermission[] {
    const permissions = new Set<ToolPermission>();
    for (const name of toolNames) {
      const tool = this.tools.get(name);
      if (tool) permissions.add(tool.definition.permission);
    }
    return [...permissions];
  }
}
