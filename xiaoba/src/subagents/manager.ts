import { readFile } from "node:fs/promises";
import path from "node:path";
import type { RunResult } from "../runtime/types.ts";
import { ensureDir, exists, writeText } from "../utils/fs.ts";

export interface SubagentRecord {
  childRunId: string;
  childSessionId: string;
  parentRunId: string;
  parentSessionId: string;
  roleId: string;
  task: string;
  status: "running" | "completed" | "failed";
  startedAt: string;
  endedAt?: string;
  result?: string;
  error?: string;
}

export class SubagentManager {
  rootDir: string;
  recordsPath: string;

  constructor(rootDir: string) {
    this.rootDir = rootDir;
    this.recordsPath = path.join(rootDir, ".xiaoba", "subagents.json");
  }

  async list(): Promise<SubagentRecord[]> {
    if (!(await exists(this.recordsPath))) return [];
    return JSON.parse(await readFile(this.recordsPath, "utf8")) as SubagentRecord[];
  }

  async write(records: SubagentRecord[]): Promise<void> {
    await ensureDir(path.dirname(this.recordsPath));
    await writeText(this.recordsPath, `${JSON.stringify(records, null, 2)}\n`);
  }

  async delegate(
    input: Omit<SubagentRecord, "status" | "startedAt">,
    runner: () => Promise<RunResult>,
  ): Promise<RunResult> {
    const records = await this.list();
    const record: SubagentRecord = {
      ...input,
      status: "running",
      startedAt: new Date().toISOString(),
    };
    records.push(record);
    await this.write(records);
    try {
      const result = await runner();
      record.status = "completed";
      record.endedAt = new Date().toISOString();
      record.result = result.answer.slice(0, 1000);
      await this.write(records);
      return result;
    } catch (error) {
      record.status = "failed";
      record.endedAt = new Date().toISOString();
      record.error = error instanceof Error ? error.message : String(error);
      await this.write(records);
      throw error;
    }
  }
}
