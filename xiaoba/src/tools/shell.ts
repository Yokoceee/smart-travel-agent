import { spawn } from "node:child_process";
import { clampText } from "../utils/fs.ts";
import type { RegisteredTool } from "../runtime/types.ts";

const DANGEROUS_PATTERNS = [
  /\brm\s+-rf\b/i,
  /\bdel\s+\/[sfq]\b/i,
  /\brmdir\s+\/s\b/i,
  /\bformat\b/i,
  /\bshutdown\b/i,
  /\breboot\b/i,
  /\bgit\s+reset\s+--hard\b/i,
  /\bgit\s+clean\s+-[a-z]*f/i,
  /\b(curl|wget).*\|\s*(sh|bash|powershell)\b/i,
];

export function isDangerousCommand(command: string): boolean {
  return DANGEROUS_PATTERNS.some((pattern) => pattern.test(command));
}

export function createShellTool(): RegisteredTool {
  return {
    definition: {
      name: "shell",
      description: "在工作区内运行终端命令，返回退出码、标准输出和标准错误。",
      permission: "dangerous",
      mutatesWorkspace: true,
      parameters: {
        type: "object",
        properties: {
          command: { type: "string", description: "要执行的命令行" },
          timeoutMs: {
            type: "integer",
            description: "超时时间，默认 30000 毫秒",
          },
        },
        required: ["command"],
      },
    },
    async execute(args, context) {
      const command = String(args.command);
      if (isDangerousCommand(command)) {
        return {
          ok: false,
          content: "ERROR: 命令命中危险操作规则，已拒绝执行",
        };
      }
      const timeoutMs = Math.max(100, Number(args.timeoutMs ?? 30000));
      return await new Promise((resolve) => {
        const child = spawn(command, {
          cwd: context.workspace,
          env: { ...process.env, XIAOBA_RUN_ID: context.runId },
          shell: true,
          windowsHide: true,
        });
        let stdout = "";
        let stderr = "";
        let settled = false;
        const finish = (result: {
          ok: boolean;
          content: string;
          metadata?: Record<string, unknown>;
        }) => {
          if (settled) return;
          settled = true;
          clearTimeout(timer);
          resolve(result);
        };
        const timer = setTimeout(() => {
          child.kill();
          finish({
            ok: false,
            content: `ERROR: 命令执行超时 (${timeoutMs}ms)\n${stderr}`,
            metadata: { timedOut: true },
          });
        }, timeoutMs);

        child.stdout.on("data", (chunk) => {
          stdout += String(chunk);
        });
        child.stderr.on("data", (chunk) => {
          stderr += String(chunk);
        });
        child.on("error", (error) => {
          finish({ ok: false, content: `ERROR: ${error.message}` });
        });
        child.on("close", (code, signal) => {
          const ok = code === 0;
          finish({
            ok,
            content: clampText(
              `exit_code=${code ?? "null"} signal=${signal ?? "none"}\n` +
                `stdout:\n${stdout || "(empty)"}\nstderr:\n${stderr || "(empty)"}`,
            ),
            metadata: { exitCode: code, signal },
          });
        });
      });
    },
  };
}
