#!/usr/bin/env node
import { createInterface } from "node:readline/promises";
import { stdin as input, stdout as output } from "node:process";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { createModelFromEnvironment } from "./model/factory.ts";
import { HeuristicMockModel } from "./model/mock.ts";
import { AgentRuntime } from "./runtime/agent-runtime.ts";
import {
  formatPlayback,
  TraceStore,
} from "./observability/trace.ts";
import {
  extractReplayCase,
  replayRun,
} from "./observability/replay.ts";
import { runBuiltInBenchmark } from "./observability/benchmark.ts";
import { createVerifier, formatVerification } from "./observability/verifier.ts";
import { RoleRegistry } from "./roles/registry.ts";
import { SkillRegistry } from "./skills/registry.ts";
import { SubagentManager } from "./subagents/manager.ts";
import { ensureDir, writeText } from "./utils/fs.ts";

const ROOT_DIR = path.resolve(import.meta.dirname, "..");

function loadLocalEnv(): void {
  try {
    process.loadEnvFile?.(path.join(ROOT_DIR, ".env"));
  } catch {
    // .env is optional.
  }
}

interface ParsedArgs {
  positional: string[];
  flags: Map<string, string[]>;
}

function parseArgs(args: string[]): ParsedArgs {
  const positional: string[] = [];
  const flags = new Map<string, string[]>();
  let collectingFlags = false;
  for (let index = 0; index < args.length; index += 1) {
    const token = args[index];
    if (!token.startsWith("--")) {
      if (!collectingFlags) positional.push(token);
      continue;
    }
    collectingFlags = true;
    const [rawKey, inlineValue] = token.slice(2).split("=", 2);
    const key = rawKey;
    let value = inlineValue;
    if (value === undefined) {
      const next = args[index + 1];
      if (next && !next.startsWith("--")) {
        value = next;
        index += 1;
      } else {
        value = "true";
      }
    }
    const values = flags.get(key) ?? [];
    values.push(value);
    flags.set(key, values);
  }
  return { positional, flags };
}

function flag(parsed: ParsedArgs, name: string, fallback: string): string {
  return parsed.flags.get(name)?.at(-1) ?? fallback;
}

function allFlags(parsed: ParsedArgs, name: string): string[] {
  return parsed.flags.get(name) ?? [];
}

function hasFlag(parsed: ParsedArgs, name: string): boolean {
  return parsed.flags.has(name);
}

function printResult(result: Awaited<ReturnType<AgentRuntime["run"]>>): void {
  console.log(`status: ${result.status}`);
  console.log(`runId: ${result.runId}`);
  console.log(`sessionId: ${result.sessionId}`);
  console.log(`steps: ${result.steps}`);
  console.log(`skills: ${result.selectedSkills.join(", ") || "(none)"}`);
  console.log(`changedFiles: ${result.changedFiles.join(", ") || "(none)"}`);
  console.log(`verification: ${result.verificationPassed ? "passed" : "not-run/failed"}`);
  console.log(`trace: ${result.tracePath}`);
  if (result.error) console.log(`error: ${result.error}`);
  if (result.answer) console.log(`\n${result.answer}`);
}

async function commandRun(parsed: ParsedArgs): Promise<void> {
  const task = parsed.positional.join(" ").trim();
  if (!task) throw new Error('用法: xiaoba run "任务描述" [--workspace path]');
  const mode = flag(parsed, "model", process.env.XIAOBA_MODEL ?? "mock");
  const model = createModelFromEnvironment(mode);
  const runtime = new AgentRuntime({ rootDir: ROOT_DIR });
  const result = await runtime.run({
    workspace: path.resolve(flag(parsed, "workspace", process.cwd())),
    task,
    roleId: flag(parsed, "role", "coder"),
    sessionId: flag(parsed, "session", `cli-${new Date().toISOString().slice(0, 10)}`),
    runId: parsed.flags.get("run-id")?.at(-1),
    model,
    modelName: mode === "mock" ? model.name : process.env.MODEL_NAME ?? model.name,
    maxSteps: Number(flag(parsed, "max-steps", process.env.XIAOBA_MAX_STEPS ?? "8")),
    allowDangerous:
      hasFlag(parsed, "allow-dangerous") ||
      process.env.XIAOBA_ALLOW_DANGEROUS === "true",
    rollbackOnFailure: hasFlag(parsed, "rollback-on-failure"),
    verifierCommands: allFlags(parsed, "verify"),
    rootDir: ROOT_DIR,
  });
  printResult(result);
  if (result.status !== "completed") process.exitCode = 1;
}

async function commandChat(parsed: ParsedArgs): Promise<void> {
  const mode = flag(parsed, "model", process.env.XIAOBA_MODEL ?? "mock");
  const workspace = path.resolve(flag(parsed, "workspace", process.cwd()));
  const roleId = flag(parsed, "role", "coder");
  const sessionId = flag(parsed, "session", `chat-${Date.now()}`);
  const model = createModelFromEnvironment(mode);
  const runtime = new AgentRuntime({ rootDir: ROOT_DIR });
  const rl = createInterface({ input, output });
  console.log(`XiaoBa chat | workspace=${workspace} | role=${roleId} | model=${mode}`);
  console.log("输入 exit 退出。");
  try {
    while (true) {
      const task = (await rl.question("\n你> ")).trim();
      if (!task || task === "exit" || task === "quit") break;
      const result = await runtime.run({
        workspace,
        task,
        roleId,
        sessionId,
        model,
        modelName: mode === "mock" ? model.name : process.env.MODEL_NAME ?? model.name,
        allowDangerous: hasFlag(parsed, "allow-dangerous"),
        rootDir: ROOT_DIR,
      });
      printResult(result);
    }
  } finally {
    rl.close();
  }
}

async function commandTrace(parsed: ParsedArgs): Promise<void> {
  const store = new TraceStore(ROOT_DIR);
  const subcommand = parsed.positional[0] ?? "list";
  if (subcommand === "list") {
    const traces = await store.list();
    for (const trace of traces) {
      console.log(
        `${trace.metadata.runId}\t${trace.summary.status ?? "?"}\t${trace.metadata.roleId}\t${trace.metadata.task}`,
      );
    }
    return;
  }
  const runId = parsed.positional[1];
  if (!runId) throw new Error("用法: xiaoba trace show <runId>");
  if (subcommand === "show") {
    console.log(JSON.stringify(await store.load(runId), null, 2));
    return;
  }
  if (subcommand === "extract") {
    const replayCase = await extractReplayCase(store, runId);
    const out = path.resolve(flag(parsed, "out", `replay-case-${runId}.json`));
    await ensureDir(path.dirname(out));
    await writeText(out, `${JSON.stringify(replayCase, null, 2)}\n`);
    console.log(`saved replay case: ${out}`);
    return;
  }
  throw new Error(`未知 trace 子命令: ${subcommand}`);
}

async function commandReplay(parsed: ParsedArgs): Promise<void> {
  const runId = parsed.positional[0];
  if (!runId) throw new Error("用法: xiaoba replay <runId>");
  const store = new TraceStore(ROOT_DIR);
  const mode = parsed.flags.get("model")?.at(-1);
  const model =
    mode === "mock"
      ? new HeuristicMockModel()
      : mode === "openai"
        ? createModelFromEnvironment("openai")
        : undefined;
  const result = await replayRun(ROOT_DIR, store, runId, {
    workspace: parsed.flags.get("workspace")?.at(-1)
      ? path.resolve(flag(parsed, "workspace", process.cwd()))
      : undefined,
    model,
  });
  printResult(result);
}

async function commandPlayback(parsed: ParsedArgs): Promise<void> {
  const runId = parsed.positional[0] ?? (await new TraceStore(ROOT_DIR).latest())?.metadata.runId;
  if (!runId) throw new Error("还没有可回放的 Trace");
  console.log(formatPlayback(await new TraceStore(ROOT_DIR).load(runId)));
}

async function commandSkills(parsed: ParsedArgs): Promise<void> {
  const registry = new SkillRegistry(path.join(ROOT_DIR, "skills"));
  const subcommand = parsed.positional[0] ?? "list";
  if (subcommand === "reload") {
    await registry.reload();
    console.log(`已热加载 ${(await registry.status()).length} 个 Skill 版本`);
    return;
  }
  await registry.reload();
  if (subcommand === "activate") {
    const name = parsed.positional[1];
    if (!name) throw new Error("用法: xiaoba skills activate <name> [version]");
    await registry.activate(name, parsed.positional[2]);
    console.log(
      parsed.positional[2]
        ? `已激活 ${name}@${parsed.positional[2]}`
        : `已取消 ${name} 的版本固定`,
    );
    return;
  }
  const roleId = parsed.flags.get("role")?.at(-1);
  for (const skill of registry.list(roleId)) {
    console.log(
      `${skill.name}@${skill.version}\t${skill.description}\troles=${skill.allowedRoles.join(",") || "*"}`,
    );
  }
}

async function commandRoles(): Promise<void> {
  const registry = new RoleRegistry(path.join(ROOT_DIR, "roles"));
  await registry.load();
  for (const role of registry.list()) {
    console.log(
      `${role.id}\t${role.name}\ttools=${role.allowedTools.join(",")}\tpermissions=${role.permissions.join(",")}`,
    );
  }
}

async function commandVerify(parsed: ParsedArgs): Promise<void> {
  const commands = allFlags(parsed, "command");
  if (commands.length === 0) {
    throw new Error('用法: xiaoba verify --command "npm test" [--workspace path]');
  }
  const workspace = path.resolve(flag(parsed, "workspace", process.cwd()));
  const verifier = createVerifier(workspace, commands);
  const report = await verifier.run();
  console.log(formatVerification(report));
  if (!report.passed) process.exitCode = 1;
}

async function commandSubagents(): Promise<void> {
  const manager = new SubagentManager(ROOT_DIR);
  const records = await manager.list();
  if (records.length === 0) {
    console.log("尚无 Subagent 记录");
    return;
  }
  for (const record of records) {
    console.log(
      `${record.childRunId}\t${record.status}\t${record.roleId}\tparent=${record.parentRunId}\t${record.task}`,
    );
  }
}

async function commandBenchmark(parsed: ParsedArgs): Promise<void> {
  const repetitions = Number(flag(parsed, "repetitions", "1"));
  console.log(
    `运行合成 Benchmark：10 tasks × ${8} fault types × ${repetitions} repetitions`,
  );
  const summary = await runBuiltInBenchmark({
    rootDir: ROOT_DIR,
    repetitions,
  });
  const out = path.join(
    ROOT_DIR,
    ".xiaoba",
    "benchmarks",
    `${summary.results[0]?.runId.split("-task-")[0] ?? "benchmark"}.json`,
  );
  await ensureDir(path.dirname(out));
  await writeText(out, `${JSON.stringify(summary, null, 2)}\n`);
  console.log(JSON.stringify(summary.scorecard, null, 2));
  console.log(`full results: ${out}`);
}

function printHelp(): void {
  console.log(`XiaoBa-CLI

Commands:
  xiaoba run "任务" [--workspace path] [--role coder] [--model mock|openai] [--verify "命令"]
  xiaoba chat [--workspace path] [--role coder] [--model mock|openai]
  xiaoba trace list
  xiaoba trace show <runId>
  xiaoba trace extract <runId> --out case.json
  xiaoba playback [runId]
  xiaoba replay <runId> [--workspace path]
  xiaoba skills list [--role coder]
  xiaoba skills reload
  xiaoba skills activate <name> [version]
  xiaoba roles
  xiaoba verify --command "npm test" [--workspace path]
  xiaoba subagents
  xiaoba benchmark [--repetitions 1]
`);
}

async function main(): Promise<void> {
  loadLocalEnv();
  const [command, ...rest] = process.argv.slice(2);
  const parsed = parseArgs(rest);
  switch (command) {
    case "run":
      await commandRun(parsed);
      break;
    case "chat":
      await commandChat(parsed);
      break;
    case "trace":
      await commandTrace(parsed);
      break;
    case "playback":
      await commandPlayback(parsed);
      break;
    case "replay":
      await commandReplay(parsed);
      break;
    case "skills":
      await commandSkills(parsed);
      break;
    case "roles":
      await commandRoles();
      break;
    case "verify":
      await commandVerify(parsed);
      break;
    case "subagents":
      await commandSubagents();
      break;
    case "benchmark":
      await commandBenchmark(parsed);
      break;
    case "-h":
    case "--help":
    case "help":
    case undefined:
      printHelp();
      break;
    default:
      throw new Error(`未知命令: ${command}`);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(error instanceof Error ? error.message : error);
    process.exitCode = 1;
  });
}
