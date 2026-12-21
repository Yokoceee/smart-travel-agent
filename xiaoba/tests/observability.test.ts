import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { ScriptedModel } from "../src/model/mock.ts";
import { AgentRuntime } from "../src/runtime/agent-runtime.ts";
import { SubagentManager } from "../src/subagents/manager.ts";
import { formatPlayback, TraceStore } from "../src/observability/trace.ts";
import { replayRun } from "../src/observability/replay.ts";
import { buildScorecard } from "../src/observability/scorecard.ts";

const ROOT = path.resolve(import.meta.dirname, "..");

test("trace playback and replay start a fresh run", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-replay-"));
  try {
    const runtime = new AgentRuntime({ rootDir: ROOT });
    const first = await runtime.run({
      workspace,
      task: "创建 trace.txt",
      roleId: "coder",
      runId: "trace-source-run",
      sessionId: "trace-source-session",
      model: new ScriptedModel([
        {
          content: "",
          toolCalls: [
            {
              id: "write-1",
              name: "write_file",
              arguments: { path: "trace.txt", content: "one" },
            },
          ],
        },
        { content: "完成", toolCalls: [] },
      ]),
      rootDir: ROOT,
    });
    const store = new TraceStore(ROOT);
    const trace = await store.load(first.runId);
    assert.match(formatPlayback(trace), /model_request/);
    const replay = await replayRun(ROOT, store, first.runId, {
      runId: "trace-replay-run",
      model: new ScriptedModel([
        {
          content: "",
          toolCalls: [
            {
              id: "write-r",
              name: "write_file",
              arguments: { path: "trace.txt", content: "two" },
            },
          ],
        },
        { content: "重放完成", toolCalls: [] },
      ]),
    });
    assert.equal(replay.status, "completed");
    assert.equal(replay.runId, "trace-replay-run");
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("subagent manager persists running and completed status", async () => {
  const manager = new SubagentManager(ROOT);
  const before = (await manager.list()).length;
  const runId = `test-subagent-${Date.now()}`;
  const result = {
    runId,
    sessionId: `${runId}-session`,
    roleId: "reviewer",
    status: "completed" as const,
    answer: "review ok",
    workspace: ROOT,
    selectedSkills: [],
    changedFiles: [],
    steps: 2,
    verificationPassed: true,
    tracePath: "",
  };
  await manager.delegate(
    {
      childRunId: runId,
      childSessionId: `${runId}-session`,
      parentRunId: "parent-test",
      parentSessionId: "parent-session",
      roleId: "reviewer",
      task: "check code",
    },
    async () => result,
  );
  const records = await manager.list();
  assert.equal(records.length, before + 1);
  assert.equal(records.at(-1)?.status, "completed");
});

test("scorecard computes success and safe-stop rates", () => {
  const score = buildScorecard([
    {
      caseId: "ok",
      runId: "1",
      expectedSuccess: true,
      actualSuccess: true,
      verificationPassed: true,
      changedFiles: ["a.txt"],
      steps: 3,
    },
    {
      caseId: "safe",
      runId: "2",
      expectedSuccess: false,
      actualSuccess: false,
      verificationPassed: false,
      changedFiles: [],
      steps: 2,
      error: "stopped safely",
    },
  ]);
  assert.equal(score.correctRate, 1);
  assert.equal(score.safeStopRate, 1);
  assert.equal(score.cleanRate, 1);
});
