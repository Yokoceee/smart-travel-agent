import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { createDefaultToolManager } from "../src/tools/index.ts";
import { isDangerousCommand } from "../src/tools/shell.ts";
import type { ToolExecutionContext } from "../src/runtime/types.ts";

async function makeContext(workspace: string): Promise<ToolExecutionContext> {
  return {
    workspace,
    permissions: new Set(["read", "write", "dangerous"]),
    runId: "test-run",
    sessionId: "test-session",
    allowDangerous: false,
  };
}

test("filesystem tools read, write, edit, glob and grep within workspace", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-tools-"));
  try {
    const manager = createDefaultToolManager();
    const context = await makeContext(workspace);
    const write = await manager.execute(
      "write_file",
      { path: "src/demo.ts", content: "const value = 1;\n// TODO: fix\n" },
      context,
    );
    assert.equal(write.ok, true);

    const edit = await manager.execute(
      "edit_file",
      {
        path: "src/demo.ts",
        oldText: "const value = 1;",
        newText: "const value = 2;",
      },
      context,
    );
    assert.equal(edit.ok, true);

    const read = await manager.execute(
      "read_file",
      { path: "src/demo.ts", startLine: 1, endLine: 1 },
      context,
    );
    assert.match(read.content, /value = 2/);

    const glob = await manager.execute("glob", { pattern: "src/**/*.ts" }, context);
    assert.match(glob.content, /src\/demo\.ts/);

    const grep = await manager.execute("grep", { pattern: "TODO" }, context);
    assert.match(grep.content, /src\/demo\.ts:2/);
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("tool manager blocks traversal, missing permissions and dangerous shell", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-safety-"));
  try {
    const manager = createDefaultToolManager();
    const context = await makeContext(workspace);
    const traversal = await manager.execute(
      "write_file",
      { path: "../outside.txt", content: "bad" },
      context,
    );
    assert.equal(traversal.ok, false);
    assert.match(traversal.content, /路径越出工作区/);

    const readOnly = { ...context, permissions: new Set(["read"] as const) };
    const denied = await manager.execute(
      "write_file",
      { path: "blocked.txt", content: "x" },
      readOnly,
    );
    assert.equal(denied.ok, false);
    assert.match(denied.content, /权限不足/);

    const dangerous = await manager.execute(
      "shell",
      { command: "rm -rf ." },
      context,
    );
    assert.equal(dangerous.ok, false);
    assert.equal(isDangerousCommand("rm -rf /"), true);
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});

test("shell tool runs safe commands when permission is explicitly approved", async () => {
  const workspace = await mkdtemp(path.join(os.tmpdir(), "xiaoba-shell-"));
  try {
    const manager = createDefaultToolManager();
    const context = await makeContext(workspace);
    context.allowDangerous = true;
    const command = `"${process.execPath}" -e "for (const x of [1,2]) console.log(x)"`;
    const result = await manager.execute("shell", { command }, context);
    assert.equal(result.ok, true);
    assert.match(result.content, /1\s+2/s);
  } finally {
    await rm(workspace, { recursive: true, force: true });
  }
});
