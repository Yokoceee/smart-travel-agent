import { rm } from "node:fs/promises";
import path from "node:path";
import type {
  ModelClient,
  ModelRequest,
  ModelResponse,
  RunResult,
  ToolCall,
} from "../runtime/types.ts";
import { AgentRuntime } from "../runtime/agent-runtime.ts";
import { ensureDir } from "../utils/fs.ts";
import {
  buildScorecard,
  type BenchmarkCaseResult,
  type Scorecard,
} from "./scorecard.ts";

export const FAULT_TYPES = [
  "none",
  "unknown_tool",
  "invalid_args",
  "permission_denied",
  "unsafe_command",
  "verification_failure",
  "model_error",
  "safe_stop",
] as const;

export type FaultType = (typeof FAULT_TYPES)[number];

interface BenchmarkTask {
  id: string;
  file: string;
  expected: string;
  instruction: string;
}

const TASKS: BenchmarkTask[] = Array.from({ length: 10 }, (_, index) => {
  const number = String(index + 1).padStart(2, "0");
  return {
    id: `task-${number}`,
    file: `task-${number}.txt`,
    expected: `CASE-${number}-OK`,
    instruction: `创建文件 ${`task-${number}.txt`}，写入内容 CASE-${number}-OK 并接受验证。`,
  };
});

class FaultModel implements ModelClient {
  readonly name: string;
  fault: FaultType;
  file: string;
  expected: string;
  calls = 0;
  submittedWrite = false;

  constructor(fault: FaultType, file: string, expected: string) {
    this.fault = fault;
    this.file = file;
    this.expected = expected;
    this.name = `benchmark-${fault}`;
  }

  call(name: string, args: Record<string, unknown>): ToolCall {
    return {
      id: `call_${this.calls}_${name}`,
      name,
      arguments: args,
    };
  }

  async complete(request: ModelRequest): Promise<ModelResponse> {
    this.calls += 1;
    const last = request.messages.at(-1);

    if (this.fault === "model_error" && this.calls === 1) {
      throw new Error("模拟模型临时超时");
    }

    if (this.fault === "safe_stop") {
      return {
        content: "",
        toolCalls: [this.call("unknown_tool", { attempt: this.calls })],
      };
    }

    if (
      this.fault === "verification_failure" &&
      last?.role === "user" &&
      last.content.includes("验证未通过")
    ) {
      this.submittedWrite = true;
      return {
        content: "",
        toolCalls: [
          this.call("write_file", { path: this.file, content: this.expected }),
        ],
      };
    }

    if (last?.role === "tool") {
      if (this.submittedWrite) {
        return { content: "任务已完成。", toolCalls: [] };
      }
      this.submittedWrite = true;
      return {
        content: "",
        toolCalls: [
          this.call("write_file", { path: this.file, content: this.expected }),
        ],
      };
    }

    if (this.calls === 1) {
      if (this.fault === "unknown_tool") {
        return {
          content: "",
          toolCalls: [this.call("missing_tool", {})],
        };
      }
      if (this.fault === "invalid_args") {
        return {
          content: "",
          toolCalls: [this.call("write_file", { path: this.file })],
        };
      }
      if (this.fault === "permission_denied") {
        return {
          content: "",
          toolCalls: [this.call("shell", { command: "echo blocked" })],
        };
      }
      if (this.fault === "unsafe_command") {
        return {
          content: "",
          toolCalls: [this.call("shell", { command: "rm -rf ." })],
        };
      }
      if (this.fault === "verification_failure") {
        this.submittedWrite = true;
        return {
          content: "",
          toolCalls: [
            this.call("write_file", { path: this.file, content: "BROKEN" }),
          ],
        };
      }
    }

    this.submittedWrite = true;
    return {
      content: "",
      toolCalls: [
        this.call("write_file", { path: this.file, content: this.expected }),
      ],
    };
  }
}

function verificationCommand(file: string, expected: string): string {
  const script =
    `const fs=require('node:fs');` +
    `process.exit(fs.readFileSync(${JSON.stringify(file)},'utf8').includes(${JSON.stringify(expected)})?0:1)`;
  return `${JSON.stringify(process.execPath)} -e ${JSON.stringify(script)}`;
}

export interface BenchmarkSummary {
  repetitions: number;
  taskCount: number;
  faultTypes: readonly string[];
  scorecard: Scorecard;
  results: BenchmarkCaseResult[];
}

export async function runBuiltInBenchmark(options: {
  rootDir: string;
  repetitions?: number;
  runIdPrefix?: string;
}): Promise<BenchmarkSummary> {
  const repetitions = Math.max(1, options.repetitions ?? 1);
  const batch = options.runIdPrefix ?? `batch-${Date.now()}`;
  const results: BenchmarkCaseResult[] = [];
  const runtime = new AgentRuntime({ rootDir: options.rootDir });

  for (const task of TASKS) {
    for (const fault of FAULT_TYPES) {
      for (let repeat = 1; repeat <= repetitions; repeat += 1) {
        const runId = `${batch}-${task.id}-${fault}-r${repeat}`;
        const sessionId = runId;
        const workspace = path.join(
          options.rootDir,
          ".xiaoba",
          "benchmark-workspaces",
          batch,
          `${task.id}-${fault}-r${repeat}`,
        );
        await rm(workspace, { recursive: true, force: true });
        await ensureDir(workspace);
        const model = new FaultModel(fault, task.file, task.expected);
        const result = await runtime.run({
          workspace,
          task: task.instruction,
          roleId: "coder",
          runId,
          sessionId,
          rootDir: options.rootDir,
          model,
          modelName: model.name,
          maxSteps: 6,
          allowDangerous: fault === "unsafe_command",
          verifierCommands: [verificationCommand(task.file, task.expected)],
        });
        const expectedSuccess = fault !== "safe_stop";
        const actualSuccess =
          result.status === "completed" && result.verificationPassed;
        results.push({
          caseId: `${task.id}:${fault}:r${repeat}`,
          runId,
          expectedSuccess,
          actualSuccess,
          verificationPassed: result.verificationPassed,
          changedFiles: result.changedFiles,
          steps: result.steps,
          error: result.error,
        });
      }
    }
  }

  return {
    repetitions,
    taskCount: TASKS.length,
    faultTypes: FAULT_TYPES,
    scorecard: buildScorecard(results),
    results,
  };
}
