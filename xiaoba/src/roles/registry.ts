import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import type { RoleDefinition } from "../runtime/types.ts";

export class RoleRegistry {
  rootDir: string;
  roles = new Map<string, RoleDefinition>();

  constructor(rootDir: string) {
    this.rootDir = rootDir;
  }

  async load(): Promise<void> {
    this.roles.clear();
    const entries = await readdir(this.rootDir, { withFileTypes: true }).catch(
      () => [],
    );
    for (const entry of entries) {
      if (!entry.isFile() || !entry.name.endsWith(".json")) continue;
      const raw = await readFile(path.join(this.rootDir, entry.name), "utf8");
      const role = JSON.parse(raw) as RoleDefinition;
      if (!role.id || !role.systemPrompt) {
        throw new Error(`角色文件缺少 id/systemPrompt: ${entry.name}`);
      }
      this.roles.set(role.id, role);
    }
  }

  list(): RoleDefinition[] {
    return [...this.roles.values()].sort((a, b) => a.id.localeCompare(b.id));
  }

  get(id: string): RoleDefinition {
    const role = this.roles.get(id);
    if (!role) {
      throw new Error(
        `未知角色 ${id}。可用角色: ${this.list().map((item) => item.id).join(", ")}`,
      );
    }
    return role;
  }
}
