import { rm } from "node:fs/promises";
import path from "node:path";
import { AgentRuntime } from "../src/runtime/agent-runtime.ts";
import { ScriptedModel } from "../src/model/mock.ts";
import { formatPlayback, TraceStore } from "../src/observability/trace.ts";
import { SubagentManager } from "../src/subagents/manager.ts";
import { ensureDir } from "../src/utils/fs.ts";

const ROOT = path.resolve(import.meta.dirname, "..");
const workspace = path.join(ROOT, ".xiaoba", "demo-workspace");
await rm(path.join(ROOT, ".xiaoba"), { recursive: true, force: true });
await ensureDir(workspace);

function verifyFile(file: string, expected: string): string {
  const script =
    `const fs=require('node:fs');` +
    `process.exit(fs.readFileSync(${JSON.stringify(file)},'utf8').includes(${JSON.stringify(expected)})?0:1)`;
  return `${JSON.stringify(process.execPath)} -e ${JSON.stringify(script)}`;
}

console.log("1) Verified coding loop");
const runtime = new AgentRuntime({ rootDir: ROOT });
const result = await runtime.run({
  workspace,
  task: "创建 hello.txt，写入 HELLO XIAOBA，并运行验证",
  roleId: "coder",
  sessionId: "demo-main-session",
  runId: "demo-main-run",
  model: new ScriptedModel([
    {
      content: "",
      toolCalls: [
        {
          id: "demo-write",
          name: "write_file",
          arguments: { path: "hello.txt", content: "HELLO XIAOBA\n" },
        },
      ],
    },
    { content: "文件已创建，验证通过。", toolCalls: [] },
  ]),
  verifierCommands: [verifyFile("hello.txt", "HELLO XIAOBA")],
  rootDir: ROOT,
});
console.log(JSON.stringify(result, null, 2));

console.log("\n2) Trace playback");
const trace = await new TraceStore(ROOT).load(result.runId);
console.log(formatPlayback(trace).split("\n").slice(0, 24).join("\n"));

console.log("\n3) Subagent isolation");
const subagentRuntime = new AgentRuntime({ rootDir: ROOT });
const subagentRun = await subagentRuntime.run({
  workspace,
  task: "请让 reviewer 检查当前工作区文件",
  roleId: "coder",
  sessionId: "demo-subagent-session",
  runId: "demo-subagent-run",
  model: new ScriptedModel([
    {
      content: "",
      toolCalls: [
        {
          id: "demo-delegate",
          name: "delegate_task",
          arguments: {
            roleId: "reviewer",
            task: "检查当前工作区包含哪些文件，并给出简短评审",
          },
        },
      ],
    },
    { content: "已收到 Subagent 的隔离评审结果。", toolCalls: [] },
  ]),
  rootDir: ROOT,
});
console.log(JSON.stringify(subagentRun, null, 2));
console.log(
  "subagent records:",
  JSON.stringify(
    (await new SubagentManager(ROOT).list()).filter((record) =>
      record.parentRunId.startsWith("demo-subagent-run"),
    ),
    null,
    2,
  ),
);

console.log("\nDemo complete.");
