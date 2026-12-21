import { copyFile, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { createModelFromEnvironment } from "../model/factory.ts";
import { HeuristicMockModel } from "../model/mock.ts";
import { createDefaultToolManager } from "../tools/index.ts";
import { RoleRegistry } from "../roles/registry.ts";
import { formatSkillPrompt, SkillRegistry } from "../skills/registry.ts";
import { SubagentManager } from "../subagents/manager.ts";
import { TraceRecorder } from "../observability/trace.ts";
import {
  formatVerification,
  createVerifier,
} from "../observability/verifier.ts";
import {
  clampText,
  ensureDir,
  exists,
  readText,
  resolveInside,
  writeText,
} from "../utils/fs.ts";
import { StateMachine } from "./state-machine.ts";
import { ToolManager } from "./tool-manager.ts";
import type {
  ChatMessage,
  ModelClient,
  ModelResponse,
  RegisteredTool,
  RoleDefinition,
  RunResult,
  RuntimeConfig,
  RuntimeStatus,
  SkillDefinition,
  ToolExecutionContext,
} from "./types.ts";

interface SessionDocument {
  sessionId: string;
  roleId: string;
  model: string;
  updatedAt: string;
  messages: Array<Pick<ChatMessage, "role" | "content">>;
  lastRunId: string;
}

function sessionFileName(sessionId: string): string {
  return `${sessionId.replace(/[^a-zA-Z0-9._-]/g, "_")}.json`;
}

export class AgentRuntime {
  rootDir: string;
  toolManager: ToolManager;
  roleRegistry: RoleRegistry;
  skillRegistry: SkillRegistry;
  subagentManager: SubagentManager;
  currentConfig?: RuntimeConfig;
  currentRole?: RoleDefinition;
  currentModel?: ModelClient;
  currentRunId = "";
  currentSessionId = "";
  subagentCounter = 0;

  constructor(options: {
    rootDir?: string;
    toolManager?: ToolManager;
  } = {}) {
    this.rootDir = path.resolve(
      options.rootDir ?? path.join(import.meta.dirname, "..", ".."),
    );
    this.toolManager = options.toolManager ?? createDefaultToolManager();
    this.roleRegistry = new RoleRegistry(path.join(this.rootDir, "roles"));
    this.skillRegistry = new SkillRegistry(path.join(this.rootDir, "skills"));
    this.subagentManager = new SubagentManager(this.rootDir);
  }

  registerDelegateTool(): void {
    if (this.toolManager.has("delegate_task")) return;
    const delegateTool: RegisteredTool = {
      definition: {
        name: "delegate_task",
        description:
          "把独立的只读分析或代码审查任务交给隔离的子 Agent，子会话有独立上下文并返回结果摘要。",
        permission: "read",
        parameters: {
          type: "object",
          properties: {
            task: { type: "string", description: "交给子 Agent 的完整任务" },
            roleId: {
              type: "string",
              description: "子 Agent 角色，例如 reviewer 或 planner",
            },
          },
          required: ["task"],
        },
      },
      execute: async (args) => {
        const roleId = String(args.roleId ?? "reviewer");
        const task = String(args.task);
        const result = await this.delegateToSubagent(task, roleId);
        return {
          ok: result.status === "completed",
          content:
            result.status === "completed"
              ? `Subagent ${roleId} 完成，runId=${result.runId}\n${result.answer}`
              : `Subagent ${roleId} 失败：${result.error ?? "unknown error"}`,
          metadata: {
            childRunId: result.runId,
            childSessionId: result.sessionId,
          },
        };
      },
    };
    this.toolManager.register(delegateTool);
  }

  async delegateToSubagent(task: string, roleId: string): Promise<RunResult> {
    if (!this.currentConfig || !this.currentRole || !this.currentModel) {
      throw new Error("Runtime 尚未初始化，无法创建 Subagent");
    }
    const config = this.currentConfig;
    const role = this.roleRegistry.get(roleId);
    const childIndex = ++this.subagentCounter;
    const childRunId = `${this.currentRunId}:sub:${childIndex}`;
    const childSessionId = `${this.currentSessionId}:sub:${childIndex}`;
    const modelFactory = (): ModelClient => {
      if (config.modelFactory) return config.modelFactory();
      if (this.currentModel?.name === "mock") return new HeuristicMockModel();
      if (this.currentModel?.name === "openai-compatible") {
        return createModelFromEnvironment("openai");
      }
      return new HeuristicMockModel();
    };

    return this.subagentManager.delegate(
      {
        childRunId,
        childSessionId,
        parentRunId: this.currentRunId,
        parentSessionId: this.currentSessionId,
        roleId: role.id,
        task,
      },
      async () => {
        const child = new AgentRuntime({ rootDir: this.rootDir });
        return child.run({
          workspace: config.workspace,
          task,
          roleId: role.id,
          sessionId: childSessionId,
          runId: childRunId,
          parentRunId: this.currentRunId,
          parentSessionId: this.currentSessionId,
          isSubagent: true,
          model: modelFactory(),
          allowDangerous: false,
          maxSteps: role.maxSteps ?? config.maxSteps,
          rootDir: this.rootDir,
        });
      },
    );
  }

  async run(config: RuntimeConfig): Promise<RunResult> {
    const workspace = path.resolve(config.workspace);
    if (!(await exists(workspace))) {
      throw new Error(`工作区不存在: ${workspace}`);
    }
    const model = config.model ?? config.modelFactory?.() ?? createModelFromEnvironment();
    await this.roleRegistry.load();
    const role = this.roleRegistry.get(config.roleId ?? "coder");
    this.currentConfig = config;
    this.currentRole = role;
    this.currentModel = model;

    this.currentRunId =
      config.runId ??
      `run-${new Date().toISOString().replace(/[-:.TZ]/g, "").slice(0, 14)}-${Math.random()
        .toString(36)
        .slice(2, 7)}`;
    this.currentSessionId =
      config.sessionId ??
      `session-${new Date().toISOString().slice(0, 10).replaceAll("-", "")}`;

    const selectedSkills = (await this.loadSkills(role, config.task)) ?? [];
    if (role.allowSubagents && !config.isSubagent) {
      this.registerDelegateTool();
    }
    let allowedTools = role.allowedTools.filter((name) => this.toolManager.has(name));
    let permissions = new Set(role.permissions);
    if (selectedSkills.length > 0) {
      const skillTools = new Set(
        selectedSkills.flatMap((skill) => skill.allowedTools),
      );
      if (skillTools.size > 0) {
        allowedTools = allowedTools.filter((name) => skillTools.has(name));
      }
      const skillPermissions = new Set(
        selectedSkills.flatMap((skill) => skill.permissions),
      );
      if (skillPermissions.size > 0) {
        permissions = new Set(
          [...permissions].filter((permission) =>
            skillPermissions.has(permission),
          ),
        );
      }
    }
    const maxSteps = Math.max(1, config.maxSteps ?? role.maxSteps ?? 8);
    const trace = new TraceRecorder(this.rootDir, {
      runId: this.currentRunId,
      sessionId: this.currentSessionId,
      roleId: role.id,
      task: config.task,
      workspace,
      model: config.modelName ?? model.name,
      parentRunId: config.parentRunId,
      parentSessionId: config.parentSessionId,
      verifierCommands: config.verifierCommands ?? [],
    });
    const machine = new StateMachine();
    const changedFiles = new Set<string>();
    const backups = new Map<string, string | null>();
    const checkpointDir = path.join(
      this.rootDir,
      ".xiaoba",
      "checkpoints",
      this.currentRunId.replaceAll(":", "_"),
    );

    const persistTrace = async (extra: Record<string, unknown> = {}): Promise<void> => {
      await trace.save({
        status: machine.status,
        steps: Number(extra.steps ?? 0),
        changedFiles: [...changedFiles],
        verificationPassed: Boolean(extra.verificationPassed ?? false),
        answer: typeof extra.answer === "string" ? extra.answer : undefined,
        error: typeof extra.error === "string" ? extra.error : undefined,
      });
    };
    const emit = async (
      type: string,
      data: Record<string, unknown> = {},
      extra: Record<string, unknown> = {},
    ): Promise<void> => {
      await trace.record(type, data);
      await persistTrace(extra);
    };
    const setState = async (
      next: RuntimeStatus,
      reason: string,
      extra: Record<string, unknown> = {},
    ): Promise<void> => {
      const transition = machine.transition(next, reason);
      await emit("state_change", { ...transition }, extra);
    };
    const beforeWrite = async (absolutePath: string): Promise<void> => {
      if (backups.has(absolutePath)) return;
      if (await exists(absolutePath)) {
        const relative = path.relative(workspace, absolutePath);
        const backupPath = path.join(checkpointDir, relative);
        await ensureDir(path.dirname(backupPath));
        await copyFile(absolutePath, backupPath);
        backups.set(absolutePath, backupPath);
      } else {
        backups.set(absolutePath, null);
      }
    };
    const rollback = async (): Promise<void> => {
      for (const [originalPath, backupPath] of backups) {
        if (backupPath) {
          await ensureDir(path.dirname(originalPath));
          await copyFile(backupPath, originalPath);
        } else {
          await rm(originalPath, { force: true });
        }
      }
    };
    const context: ToolExecutionContext = {
      workspace,
      permissions,
      runId: this.currentRunId,
      sessionId: this.currentSessionId,
      allowDangerous: Boolean(config.allowDangerous),
      beforeWrite,
    };

    await setState("thinking", "任务开始");
    await emit("skill_select", {
      skills: selectedSkills.map((skill) => `${skill.name}@${skill.version}`),
    });
    await emit("session_start", { sessionId: this.currentSessionId });

    const history = await this.loadSession(this.currentSessionId);
    const skillPrompt = formatSkillPrompt(selectedSkills);
    const systemPrompt = [role.systemPrompt, skillPrompt].filter(Boolean).join("\n\n");
    const messages: ChatMessage[] = [
      { role: "system", content: systemPrompt },
      ...history.slice(-10),
      { role: "user", content: config.task },
    ];
    const tools = this.toolManager.modelTools(allowedTools);
    const verifier = createVerifier(workspace, config.verifierCommands ?? []);
    let answer = "";
    let steps = 0;
    let verificationPassed = (config.verifierCommands ?? []).length === 0;
    let terminalError: string | undefined;
    let toolFailureStreak = 0;

    try {
      for (let step = 1; step <= maxSteps; step += 1) {
        steps = step;
        await setState("thinking", `模型决策 第 ${step} 轮`, { steps });
        await emit("model_request", {
          step,
          model: config.modelName ?? model.name,
          messageCount: messages.length,
          tools: tools.map((tool) => tool.name),
        }, { steps });

        let response: ModelResponse | undefined;
        let modelError: unknown;
        for (let attempt = 1; attempt <= 2; attempt += 1) {
          try {
            response = await model.complete({
              model: config.modelName,
              messages,
              tools,
              temperature: 0.1,
            });
            break;
          } catch (error) {
            modelError = error;
            await emit(
              "error",
              {
                stage: "model",
                attempt,
                message: error instanceof Error ? error.message : String(error),
              },
              { steps },
            );
            if (attempt < 2) {
              await setState("recovering", "模型调用失败，准备重试", { steps });
              await setState("thinking", "重新请求模型", { steps });
            }
          }
        }
        if (!response) {
          throw modelError instanceof Error
            ? modelError
            : new Error(String(modelError));
        }

        await emit(
          "model_response",
          {
            step,
            content: clampText(response.content, 2000),
            toolCalls: response.toolCalls.map((call) => ({
              id: call.id,
              name: call.name,
              arguments: call.arguments,
            })),
            usage: response.usage ?? {},
          },
          { steps },
        );

        messages.push({
          role: "assistant",
          content: response.content,
          toolCalls: response.toolCalls.length > 0 ? response.toolCalls : undefined,
        });

        if (response.toolCalls.length === 0) {
          answer = response.content;
          if ((config.verifierCommands ?? []).length > 0) {
            await setState("verifying", "执行验证", { steps, answer });
            const report = await verifier.run();
            verificationPassed = report.passed;
            await emit(
              "verification",
              { passed: report.passed, report },
              { steps, answer, verificationPassed },
            );
            if (report.passed) {
              await setState("completed", "验证通过", {
                steps,
                answer,
                verificationPassed,
              });
              break;
            }
            const feedback = `验证未通过，请根据结果继续修复：\n${formatVerification(report)}`;
            messages.push({ role: "user", content: feedback });
            if (step === maxSteps) {
              terminalError = "达到最大步骤后仍未通过验证";
              await setState("failed", terminalError, {
                steps,
                answer,
                verificationPassed,
                error: terminalError,
              });
              break;
            }
            await setState("recovering", "验证失败，进入修复", {
              steps,
              answer,
              verificationPassed,
            });
            await setState("thinking", "根据验证反馈重新规划", { steps });
            continue;
          }
          verificationPassed = true;
          await setState("completed", "模型给出最终答复", {
            steps,
            answer,
            verificationPassed,
          });
          break;
        }

        await setState("acting", "执行工具调用", { steps });
        let successes = 0;
        for (const call of response.toolCalls) {
          await emit(
            "tool_call",
            { id: call.id, name: call.name, arguments: call.arguments },
            { steps },
          );
          const result = await this.toolManager.execute(call.name, call.arguments, context);
          await emit(
            "tool_result",
            {
              id: call.id,
              name: call.name,
              ok: result.ok,
              content: clampText(result.content, 4000),
              metadata: result.metadata ?? {},
            },
            { steps },
          );
          messages.push({
            role: "tool",
            toolCallId: call.id,
            content: result.content,
          });
          if (result.ok) {
            successes += 1;
            toolFailureStreak = 0;
            const files = result.metadata?.changedFiles;
            if (Array.isArray(files)) {
              for (const file of files) {
                changedFiles.add(String(file));
                await emit("file_change", { path: String(file), tool: call.name }, { steps });
              }
            }
          } else {
            toolFailureStreak += 1;
            await emit(
              "error",
              { stage: "tool", name: call.name, message: result.content },
              { steps },
            );
          }
        }
        await setState("observing", "汇总工具结果", { steps });
        if (successes === 0 && toolFailureStreak >= 2) {
          await setState("recovering", "连续工具失败，停止无效重试", { steps });
          terminalError = "连续两次工具调用失败，Runtime 已安全停止";
          await setState("failed", terminalError, {
            steps,
            answer,
            verificationPassed,
            error: terminalError,
          });
          break;
        }
        if (step === maxSteps) {
          terminalError = `达到最大步骤数 ${maxSteps}，未得到最终答复`;
          await setState("failed", terminalError, {
            steps,
            answer,
            verificationPassed,
            error: terminalError,
          });
        }
      }

      if (machine.status !== "completed" && machine.status !== "failed") {
        terminalError = "Runtime 未进入终态";
        await setState("failed", terminalError, {
          steps,
          answer,
          verificationPassed,
          error: terminalError,
        });
      }
    } catch (error) {
      terminalError = error instanceof Error ? error.message : String(error);
      await emit("error", { stage: "runtime", message: terminalError }, { steps });
      if (!machine.isTerminal()) {
        await setState("failed", terminalError, {
          steps,
          answer,
          verificationPassed,
          error: terminalError,
        });
      }
    }

    if (machine.status === "failed" && config.rollbackOnFailure) {
      try {
        await rollback();
        await emit("rollback", {
          files: [...backups.keys()].map((file) => path.relative(workspace, file)),
        });
      } catch (error) {
        await emit("error", {
          stage: "rollback",
          message: error instanceof Error ? error.message : String(error),
        });
      }
    }

    await trace.save({
      status: machine.status,
      steps,
      changedFiles: [...changedFiles],
      verificationPassed,
      answer,
      error: terminalError,
    });
    await this.saveSession({
      sessionId: this.currentSessionId,
      roleId: role.id,
      model: config.modelName ?? model.name,
      updatedAt: new Date().toISOString(),
      lastRunId: this.currentRunId,
      messages: messages
        .filter((message) => message.role === "user" || message.role === "assistant")
        .map((message) => ({
          role: message.role,
          content: clampText(message.content, 4000),
        }))
        .slice(-12),
    });

    return {
      runId: this.currentRunId,
      sessionId: this.currentSessionId,
      roleId: role.id,
      status: machine.status,
      answer,
      workspace,
      selectedSkills: selectedSkills.map((skill) => `${skill.name}@${skill.version}`),
      changedFiles: [...changedFiles],
      steps,
      verificationPassed,
      error: terminalError,
      tracePath: trace.tracePath,
    };
  }

  async loadSkills(role: RoleDefinition, task: string): Promise<SkillDefinition[]> {
    await this.skillRegistry.reload();
    return this.skillRegistry.match(task, role.id);
  }

  get sessionDir(): string {
    return path.join(this.rootDir, ".xiaoba", "sessions");
  }

  async loadSession(sessionId: string): Promise<ChatMessage[]> {
    const file = path.join(this.sessionDir, sessionFileName(sessionId));
    if (!(await exists(file))) return [];
    try {
      const session = JSON.parse(await readFile(file, "utf8")) as SessionDocument;
      return session.messages.map((message) => ({
        role: message.role,
        content: message.content,
      }));
    } catch {
      return [];
    }
  }

  async saveSession(session: SessionDocument): Promise<void> {
    await ensureDir(this.sessionDir);
    await writeText(
      path.join(this.sessionDir, sessionFileName(session.sessionId)),
      `${JSON.stringify(session, null, 2)}\n`,
    );
  }
}
