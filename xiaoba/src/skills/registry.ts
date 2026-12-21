import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import type { SkillDefinition, ToolPermission } from "../runtime/types.ts";
import { ensureDir, writeText } from "../utils/fs.ts";

function parseList(value: string): string[] {
  const trimmed = value.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith("[") && trimmed.endsWith("]")) {
    return trimmed
      .slice(1, -1)
      .split(",")
      .map((item) => item.trim().replace(/^['"]|['"]$/g, ""))
      .filter(Boolean);
  }
  return trimmed
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function parseSkillDocument(
  raw: string,
  filePath: string,
): SkillDefinition {
  const match = raw.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  if (!match) {
    throw new Error(`SKILL.md 缺少 frontmatter: ${filePath}`);
  }
  const metadata: Record<string, string> = {};
  for (const line of match[1].split(/\r?\n/)) {
    const separator = line.indexOf(":");
    if (separator < 0) continue;
    const key = line.slice(0, separator).trim();
    const value = line.slice(separator + 1).trim();
    metadata[key] = value;
  }
  const name = metadata.name;
  const description = metadata.description ?? "";
  if (!name) throw new Error(`SKILL.md 缺少 name: ${filePath}`);
  return {
    name,
    description,
    version: metadata.version ?? "0.1.0",
    path: filePath,
    body: match[2].trim(),
    triggers: metadata.triggers ? parseList(metadata.triggers) : [],
    allowedRoles: metadata.roles ? parseList(metadata.roles) : [],
    allowedTools: metadata.allowedTools
      ? parseList(metadata.allowedTools)
      : [],
    permissions: (metadata.permissions
      ? parseList(metadata.permissions)
      : []) as ToolPermission[],
    metadata,
  };
}

function compareVersion(a: string, b: string): number {
  const left = a.split(".").map(Number);
  const right = b.split(".").map(Number);
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const diff = (left[index] ?? 0) - (right[index] ?? 0);
    if (diff !== 0) return diff;
  }
  return 0;
}

async function findSkillFiles(directory: string): Promise<string[]> {
  const entries = await readdir(directory, { withFileTypes: true }).catch(
    () => [],
  );
  const files: string[] = [];
  for (const entry of entries) {
    const fullPath = path.join(directory, entry.name);
    if (entry.isFile() && entry.name.toLowerCase() === "skill.md") {
      files.push(fullPath);
    } else if (entry.isDirectory()) {
      files.push(...(await findSkillFiles(fullPath)));
    }
  }
  return files;
}

export class SkillRegistry {
  rootDir: string;
  activationPath: string;
  skills = new Map<string, Map<string, SkillDefinition>>();
  activeVersion = new Map<string, string>();
  lastReloadAt = 0;

  constructor(rootDir: string) {
    this.rootDir = rootDir;
    this.activationPath = path.join(
      path.dirname(rootDir),
      ".xiaoba",
      "skill-activation.json",
    );
  }

  async reload(): Promise<void> {
    this.skills.clear();
    const entries = await readdir(this.rootDir, { withFileTypes: true }).catch(
      () => [],
    );
    for (const entry of entries) {
      if (!entry.isDirectory()) continue;
      const directory = path.join(this.rootDir, entry.name);
      for (const filePath of await findSkillFiles(directory)) {
        const skill = parseSkillDocument(await readFile(filePath, "utf8"), filePath);
        const versions = this.skills.get(skill.name) ?? new Map();
        versions.set(skill.version, skill);
        this.skills.set(skill.name, versions);
      }
    }
    try {
      const saved = JSON.parse(
        await readFile(this.activationPath, "utf8"),
      ) as Record<string, string>;
      for (const [name, version] of Object.entries(saved)) {
        if (this.skills.get(name)?.has(version)) {
          this.activeVersion.set(name, version);
        }
      }
    } catch {
      // No activation file yet.
    }
    this.lastReloadAt = Date.now();
  }

  async ensureFresh(): Promise<void> {
    if (!this.lastReloadAt) await this.reload();
  }

  async activate(name: string, version?: string): Promise<void> {
    const versions = this.skills.get(name);
    if (!versions) throw new Error(`未知 Skill: ${name}`);
    if (version) {
      if (!versions.has(version)) {
        throw new Error(`Skill ${name} 不存在版本 ${version}`);
      }
      this.activeVersion.set(name, version);
    } else {
      this.activeVersion.delete(name);
    }
    await ensureDir(path.dirname(this.activationPath));
    await writeText(
      this.activationPath,
      `${JSON.stringify(Object.fromEntries(this.activeVersion), null, 2)}\n`,
    );
  }

  get(name: string, version?: string): SkillDefinition {
    const versions = this.skills.get(name);
    if (!versions) throw new Error(`未知 Skill: ${name}`);
    const chosenVersion = version ?? this.activeVersion.get(name);
    if (chosenVersion) return versions.get(chosenVersion) as SkillDefinition;
    return [...versions.values()].sort((a, b) =>
      compareVersion(b.version, a.version),
    )[0];
  }

  list(roleId?: string): SkillDefinition[] {
    const names = [...this.skills.keys()].sort();
    const result: SkillDefinition[] = [];
    for (const name of names) {
      const skill = this.get(name);
      if (
        roleId &&
        skill.allowedRoles.length > 0 &&
        !skill.allowedRoles.includes(roleId)
      ) {
        continue;
      }
      result.push(skill);
    }
    return result;
  }

  match(task: string, roleId: string, limit = 2): SkillDefinition[] {
    const lowerTask = task.toLowerCase();
    const candidates = this.list(roleId).map((skill) => {
      let score = 0;
      for (const trigger of skill.triggers) {
        if (lowerTask.includes(trigger.toLowerCase())) score += 10;
      }
      for (const word of skill.description.toLowerCase().split(/\s+/)) {
        if (word.length >= 2 && lowerTask.includes(word)) score += 1;
      }
      return { skill, score };
    });
    return candidates
      .filter((item) => item.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, limit)
      .map((item) => item.skill);
  }

  async status(): Promise<Array<{ name: string; version: string; path: string }>> {
    await this.ensureFresh();
    const result: Array<{ name: string; version: string; path: string }> = [];
    for (const [name, versions] of this.skills) {
      for (const [version, skill] of versions) {
        result.push({ name, version, path: skill.path });
      }
    }
    return result.sort((a, b) => a.name.localeCompare(b.name) || compareVersion(a.version, b.version));
  }
}

export function formatSkillPrompt(skills: SkillDefinition[]): string {
  if (skills.length === 0) return "";
  return skills
    .map(
      (skill) =>
        `【Skill: ${skill.name}@${skill.version}】\n${skill.body}`,
    )
    .join("\n\n");
}
