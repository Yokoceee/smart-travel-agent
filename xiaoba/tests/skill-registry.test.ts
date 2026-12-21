import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import {
  formatSkillPrompt,
  parseSkillDocument,
  SkillRegistry,
} from "../src/skills/registry.ts";

const ROOT = path.resolve(import.meta.dirname, "..");

test("skill frontmatter parser preserves body and metadata", () => {
  const skill = parseSkillDocument(
    `---
name: demo-skill
description: demo workflow
version: 1.2.3
triggers: [demo, 示例]
roles: [coder]
allowedTools: [read_file, grep]
permissions: [read]
---
# Steps
1. Read first.
`,
    "demo/SKILL.md",
  );
  assert.equal(skill.name, "demo-skill");
  assert.equal(skill.version, "1.2.3");
  assert.deepEqual(skill.triggers, ["demo", "示例"]);
  assert.match(skill.body, /Read first/);
});

test("skill registry loads, filters by role and matches trigger", async () => {
  const registry = new SkillRegistry(path.join(ROOT, "skills"));
  await registry.reload();
  const coderSkills = registry.list("coder");
  assert.ok(coderSkills.some((skill) => skill.name === "bug-fix"));
  assert.ok(!coderSkills.some((skill) => skill.name === "code-review"));
  const matched = registry.match("请修复测试失败的错误", "coder");
  assert.equal(matched[0]?.name, "bug-fix");
  assert.match(formatSkillPrompt(matched), /Bug Fix Workflow/);
});

test("skill registry supports multiple versions and persisted activation", async () => {
  const registry = new SkillRegistry(path.join(ROOT, "skills"));
  await registry.reload();
  const versions = (await registry.status())
    .filter((item) => item.name === "bug-fix")
    .map((item) => item.version);
  assert.ok(versions.includes("1.0.0"));
  assert.ok(versions.includes("1.0.1"));
  await registry.activate("bug-fix", "1.0.0");
  assert.equal(registry.get("bug-fix").version, "1.0.0");
  await registry.activate("bug-fix");
  assert.equal(registry.get("bug-fix").version, "1.0.1");
});
