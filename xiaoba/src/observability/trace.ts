import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { ensureDir, exists, writeText } from "../utils/fs.ts";

export interface TraceEvent {
  seq: number;
  timestamp: string;
  type: string;
  data: Record<string, unknown>;
}

export interface TraceMetadata {
  runId: string;
  sessionId: string;
  roleId: string;
  task: string;
  workspace: string;
  model: string;
  parentRunId?: string;
  parentSessionId?: string;
  verifierCommands?: string[];
}

export interface TraceDocument {
  version: 1;
  metadata: TraceMetadata;
  events: TraceEvent[];
  summary: {
    status?: string;
    steps?: number;
    changedFiles?: string[];
    verificationPassed?: boolean;
    answer?: string;
    error?: string;
  };
}

export function traceFileName(runId: string): string {
  return `${runId.replace(/[^a-zA-Z0-9._-]/g, "_")}.json`;
}

export class TraceRecorder {
  rootDir: string;
  metadata: TraceMetadata;
  events: TraceEvent[] = [];
  tracePath: string;

  constructor(rootDir: string, metadata: TraceMetadata) {
    this.rootDir = rootDir;
    this.metadata = metadata;
    this.tracePath = path.join(rootDir, ".xiaoba", "traces", traceFileName(metadata.runId));
  }

  async record(type: string, data: Record<string, unknown> = {}): Promise<void> {
    this.events.push({
      seq: this.events.length + 1,
      timestamp: new Date().toISOString(),
      type,
      data,
    });
  }

  async save(summary: TraceDocument["summary"] = {}): Promise<void> {
    const previous = await this.loadRaw();
    const document: TraceDocument = {
      version: 1,
      metadata: this.metadata,
      events: this.events,
      summary: { ...(previous?.summary ?? {}), ...summary },
    };
    await ensureDir(path.dirname(this.tracePath));
    await writeText(this.tracePath, `${JSON.stringify(document, null, 2)}\n`);
  }

  async loadRaw(): Promise<TraceDocument | undefined> {
    if (!(await exists(this.tracePath))) return undefined;
    return JSON.parse(await readFile(this.tracePath, "utf8")) as TraceDocument;
  }
}

export class TraceStore {
  rootDir: string;

  constructor(rootDir: string) {
    this.rootDir = rootDir;
  }

  get traceDir(): string {
    return path.join(this.rootDir, ".xiaoba", "traces");
  }

  async list(): Promise<TraceDocument[]> {
    const names = await readdir(this.traceDir).catch(() => []);
    const docs: TraceDocument[] = [];
    for (const name of names.filter((item) => item.endsWith(".json")).sort()) {
      docs.push(
        JSON.parse(await readFile(path.join(this.traceDir, name), "utf8")) as TraceDocument,
      );
    }
    return docs.sort((a, b) =>
      b.metadata.runId.localeCompare(a.metadata.runId),
    );
  }

  async load(runId: string): Promise<TraceDocument> {
    const file = path.join(this.traceDir, traceFileName(runId));
    if (!(await exists(file))) throw new Error(`未找到 Trace: ${runId}`);
    return JSON.parse(await readFile(file, "utf8")) as TraceDocument;
  }

  async latest(): Promise<TraceDocument | undefined> {
    return (await this.list())[0];
  }
}

export function formatPlayback(trace: TraceDocument): string {
  const lines = [
    `Run: ${trace.metadata.runId}`,
    `Task: ${trace.metadata.task}`,
    `Role: ${trace.metadata.roleId}  Model: ${trace.metadata.model}`,
    `Workspace: ${trace.metadata.workspace}`,
    "---",
  ];
  for (const event of trace.events) {
    const compact = JSON.stringify(event.data);
    lines.push(
      `#${String(event.seq).padStart(3, "0")} ${event.timestamp} ${event.type} ${compact}`,
    );
  }
  lines.push("---", JSON.stringify(trace.summary, null, 2));
  return lines.join("\n");
}
