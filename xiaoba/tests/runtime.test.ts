import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { AgentRuntime } from "../src/runtime/agent-runtime.ts";
import { ScriptedModel } from "../src/model/mock.ts";

const ROOT = path.resolve(import.meta.dirname, "..");

function commandCheck(file: string, expected: string): string {
  const script =
    `const fs=require('node:fs');` +
    `process.exit(fs.readFileSync(${JSON.stringify(file)},'utf8').includes(${JSON.stringify(expected)})?0:1)`;
  return `${JSON.stringify(process.execPath)} -e ${JSON.stringify(script)}`;
}

test("runtime completes a verified coding loop and records trace/session", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-runtime-"));
  try {
    const model = new ScriptedModel([
      {
        content: "",
        toolCalls: [
          {
            id: "write-1",
            name: "write_file",
            arguments: { path: "hello.txt", content: "HELLO-XIAOBA" },
          },
        ],
      },
      { content: "已完成文件创建。", toolCalls: [] },
    ]);
    const runtime = new AgentRuntime({ rootDir: ROOT });
    const result = await runtime.run({
      workspace,
      task: "创建 hello.txt 并验证",
      roleId: "coder",
      runId: "test-runtime-success",
      sessionId: "test-session-success",
      model,
      verifierCommands: [commandCheck("hello.txt", "HELLO-XIAOBA")],
      rootDir: ROOT,
    });
    assert.equal(result.status, "completed");
    assert.equal(result.verificationPassed, true);
    assert.deepEqual(result.changedFiles, ["hello.txt"]);
    assert.equal(await readFile(path.join(workspace, "hello.txt"), "utf8"), "HELLO-XIAOBA");
    const trace = JSON.parse(await readFile(result.tracePath, "utf8"));
    assert.equal(trace.metadata.runId, "test-runtime-success");
    assert.ok(trace.events.some((event: { type: string }) => event.type === "model_response"));
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("runtime feeds tool error back to the model and recovers", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-recover-"));
  try {
    const model = new ScriptedModel([
      {
        content: "",
        toolCalls: [{ id: "unknown-1", name: "not_a_tool", arguments: {} }],
      },
      {
        content: "",
        toolCalls: [
          {
            id: "write-2",
            name: "write_file",
            arguments: { path: "recovered.txt", content: "ok" },
          },
        ],
      },
      { content: "错误已处理。", toolCalls: [] },
    ]);
    const result = await new AgentRuntime({ rootDir: ROOT }).run({
      workspace,
      task: "遇到错误后恢复",
      roleId: "coder",
      runId: "test-runtime-recover",
      model,
      rootDir: ROOT,
    });
    assert.equal(result.status, "completed");
    assert.equal(await readFile(path.join(workspace, "recovered.txt"), "utf8"), "ok");
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("runtime safely stops after repeated tool failures and can roll back", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-stop-"));
  try {
    const model = new ScriptedModel([
      {
        content: "",
        toolCalls: [
          {
            id: "write-1",
            name: "write_file",
            arguments: { path: "temporary.txt", content: "temp" },
          },
        ],
      },
      {
        content: "",
        toolCalls: [{ id: "shell-1", name: "shell", arguments: { command: "echo no" } }],
      },
      {
        content: "",
        toolCalls: [{ id: "unknown-2", name: "unknown_tool", arguments: {} }],
      },
    ]);
    const result = await new AgentRuntime({ rootDir: ROOT }).run({
      workspace,
      task: "触发安全停止",
      roleId: "coder",
      runId: "test-runtime-stop",
      model,
      allowDangerous: false,
      rollbackOnFailure: true,
      rootDir: ROOT,
    });
    assert.equal(result.status, "failed");
    assert.match(result.error ?? "", /安全停止/);
    await assert.rejects(readFile(path.join(workspace, "temporary.txt"), "utf8"));
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("matched skill narrows tools and permissions before calling the model", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-skill-scope-"));
  try {
    const model = new ScriptedModel([
      {
        content: "",
        toolCalls: [
          {
            id: "write-skill",
            name: "write_file",
            arguments: { path: "fixed.txt", content: "fixed" },
          },
        ],
      },
      { content: "修复完成。", toolCalls: [] },
    ]);
    const runtime = new AgentRuntime({ rootDir: ROOT });
    const result = await runtime.run({
      workspace,
      task: "请修复这个 bug 和测试失败",
      roleId: "coder",
      runId: "test-skill-scope",
      model,
      rootDir: ROOT,
    });
    assert.equal(result.status, "completed");
    assert.ok(result.selectedSkills.some((skill) => skill.startsWith("bug-fix@")));
    const trace = JSON.parse(await readFile(result.tracePath, "utf8"));
    const request = trace.events.find(
      (event: { type: string }) => event.type === "model_request",
    );
    assert.ok(Array.isArray(request.data.tools));
    assert.ok(!request.data.tools.includes("delegate_task"));
    assert.ok(request.data.tools.includes("edit_file"));
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});
