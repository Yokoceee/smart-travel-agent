import { readdir, stat } from "node:fs/promises";
import path from "node:path";
import {
  clampText,
  readText,
  resolveInside,
  toPosixPath,
  walkFiles,
  writeText,
} from "../utils/fs.ts";
import type {
  RegisteredTool,
  ToolExecutionContext,
  ToolResult,
} from "../runtime/types.ts";

function success(content: string, metadata?: Record<string, unknown>): ToolResult {
  return { ok: true, content: clampText(content), metadata };
}

function failure(error: unknown): ToolResult {
  return {
    ok: false,
    content: `ERROR: ${error instanceof Error ? error.message : String(error)}`,
  };
}

function globToRegExp(pattern: string): RegExp {
  const normalized = pattern.replaceAll("\\", "/");
  let output = "^";
  for (let index = 0; index < normalized.length; index += 1) {
    const char = normalized[index];
    if (char === "*") {
      if (normalized[index + 1] === "*") {
        if (normalized[index + 2] === "/") {
          output += "(?:.*/)?";
          index += 2;
        } else {
          output += ".*";
          index += 1;
        }
      } else {
        output += "[^/]*";
      }
    } else if (char === "?") {
      output += "[^/]";
    } else if ("\\^$+?.()|{}[]".includes(char)) {
      output += `\\${char}`;
    } else {
      output += char;
    }
  }
  return new RegExp(`${output}$`);
}

export function createFilesystemTools(): RegisteredTool[] {
  const readFileTool: RegisteredTool = {
    definition: {
      name: "read_file",
      description: "读取工作区内的文本文件，可指定起止行。",
      permission: "read",
      parameters: {
        type: "object",
        properties: {
          path: { type: "string", description: "相对工作区路径" },
          startLine: { type: "integer", description: "起始行，从 1 开始" },
          endLine: { type: "integer", description: "结束行，包含该行" },
        },
        required: ["path"],
      },
    },
    async execute(args, context) {
      try {
        const target = resolveInside(context.workspace, String(args.path));
        const content = await readText(target);
        const lines = content.split(/\r?\n/);
        const start = Math.max(1, Number(args.startLine ?? 1));
        const end = Math.min(lines.length, Number(args.endLine ?? lines.length));
        const selected = lines
          .slice(start - 1, end)
          .map((line, index) => `${start + index}: ${line}`)
          .join("\n");
        return success(selected, { path: String(args.path), lines: end - start + 1 });
      } catch (error) {
        return failure(error);
      }
    },
  };

  const writeFileTool: RegisteredTool = {
    definition: {
      name: "write_file",
      description: "写入或覆盖工作区内的文件，并自动创建父目录。",
      permission: "write",
      mutatesWorkspace: true,
      parameters: {
        type: "object",
        properties: {
          path: { type: "string", description: "相对工作区路径" },
          content: { type: "string", description: "完整文件内容" },
        },
        required: ["path", "content"],
      },
    },
    async execute(args, context) {
      try {
        const target = resolveInside(context.workspace, String(args.path));
        await context.beforeWrite?.(target);
        await writeText(target, String(args.content));
        return success(`已写入 ${args.path}`, {
          changedFiles: [toPosixPath(path.relative(context.workspace, target))],
        });
      } catch (error) {
        return failure(error);
      }
    },
  };

  const editFileTool: RegisteredTool = {
    definition: {
      name: "edit_file",
      description: "把文件中的一段旧文本精确替换为新文本，旧文本必须唯一出现。",
      permission: "write",
      mutatesWorkspace: true,
      parameters: {
        type: "object",
        properties: {
          path: { type: "string", description: "相对工作区路径" },
          oldText: { type: "string", description: "必须唯一匹配的旧文本" },
          newText: { type: "string", description: "替换后的新文本" },
        },
        required: ["path", "oldText", "newText"],
      },
    },
    async execute(args, context) {
      try {
        const target = resolveInside(context.workspace, String(args.path));
        const before = await readText(target);
        const oldText = String(args.oldText);
        const first = before.indexOf(oldText);
        if (first < 0) throw new Error("未找到 oldText");
        if (before.indexOf(oldText, first + oldText.length) >= 0) {
          throw new Error("oldText 出现了多次，请提供更精确的上下文");
        }
        const after = before.replace(oldText, String(args.newText));
        await context.beforeWrite?.(target);
        await writeText(target, after);
        return success(`已编辑 ${args.path}`, {
          changedFiles: [toPosixPath(path.relative(context.workspace, target))],
        });
      } catch (error) {
        return failure(error);
      }
    },
  };

  const globTool: RegisteredTool = {
    definition: {
      name: "glob",
      description: "按 glob 模式查找工作区文件，例如 **/*.ts 或 src/**/*.json。",
      permission: "read",
      parameters: {
        type: "object",
        properties: {
          pattern: { type: "string", description: "glob 模式" },
          maxResults: { type: "integer", description: "最大结果数量" },
        },
        required: ["pattern"],
      },
    },
    async execute(args, context) {
      try {
        const pattern = String(args.pattern);
        const matcher = globToRegExp(pattern);
        const files = await walkFiles(context.workspace, {
          maxFiles: Math.min(10000, Number(args.maxResults ?? 500)),
        });
        const matches = files
          .map((file) => toPosixPath(path.relative(context.workspace, file)))
          .filter((file) => matcher.test(file))
          .slice(0, Number(args.maxResults ?? 500));
        return success(matches.join("\n") || "(no matches)", {
          count: matches.length,
        });
      } catch (error) {
        return failure(error);
      }
    },
  };

  const grepTool: RegisteredTool = {
    definition: {
      name: "grep",
      description: "在文本文件中搜索正则表达式，并返回相对路径、行号与匹配行。",
      permission: "read",
      parameters: {
        type: "object",
        properties: {
          pattern: { type: "string", description: "JavaScript 正则表达式" },
          glob: { type: "string", description: "可选文件 glob，默认 **/*" },
          ignoreCase: { type: "boolean", description: "是否忽略大小写" },
          maxResults: { type: "integer", description: "最大匹配数量" },
        },
        required: ["pattern"],
      },
    },
    async execute(args, context) {
      try {
        const matcher = new RegExp(
          String(args.pattern),
          args.ignoreCase ? "i" : "",
        );
        const fileMatcher = globToRegExp(String(args.glob ?? "**/*"));
        const maxResults = Math.min(1000, Number(args.maxResults ?? 200));
        const files = await walkFiles(context.workspace, { maxFiles: 5000 });
        const output: string[] = [];

        for (const file of files) {
          const relative = toPosixPath(path.relative(context.workspace, file));
          if (!fileMatcher.test(relative)) continue;
          if ((await stat(file)).size > 1_000_000) continue;
          let content: string;
          try {
            content = await readText(file);
          } catch {
            continue;
          }
          const lines = content.split(/\r?\n/);
          for (let index = 0; index < lines.length; index += 1) {
            if (matcher.test(lines[index])) {
              output.push(`${relative}:${index + 1}: ${lines[index].trim()}`);
              if (output.length >= maxResults) break;
            }
          }
          if (output.length >= maxResults) break;
        }
        return success(output.join("\n") || "(no matches)", {
          count: output.length,
        });
      } catch (error) {
        return failure(error);
      }
    },
  };

  return [readFileTool, writeFileTool, editFileTool, globTool, grepTool];
}
