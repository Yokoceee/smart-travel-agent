import { createHash } from "node:crypto";
import {
  cp,
  mkdir,
  readFile,
  readdir,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import path from "node:path";

export const DEFAULT_IGNORES = new Set([
  ".git",
  ".xiaoba",
  "node_modules",
  ".venv",
  "dist",
  "coverage",
]);

export async function ensureDir(dir: string): Promise<void> {
  await mkdir(dir, { recursive: true });
}

export function resolveInside(root: string, input: string): string {
  const absoluteRoot = path.resolve(root);
  const target = path.resolve(absoluteRoot, input || ".");
  const relative = path.relative(absoluteRoot, target);
  if (
    relative === ".." ||
    relative.startsWith(`..${path.sep}`) ||
    path.isAbsolute(relative)
  ) {
    throw new Error(`路径越出工作区: ${input}`);
  }
  return target;
}

export async function exists(target: string): Promise<boolean> {
  try {
    await stat(target);
    return true;
  } catch {
    return false;
  }
}

export async function readText(target: string): Promise<string> {
  return readFile(target, "utf8");
}

export async function writeText(target: string, content: string): Promise<void> {
  await ensureDir(path.dirname(target));
  await writeFile(target, content, "utf8");
}

export function sha256(text: string | Uint8Array): string {
  return createHash("sha256").update(text).digest("hex");
}

export async function copyDirectory(
  source: string,
  destination: string,
): Promise<void> {
  await rm(destination, { recursive: true, force: true });
  await ensureDir(path.dirname(destination));
  await cp(source, destination, {
    recursive: true,
    filter: (src) => {
      const relative = path.relative(source, src);
      const first = relative.split(path.sep)[0];
      return !first || !DEFAULT_IGNORES.has(first);
    },
  });
}

export async function walkFiles(
  root: string,
  options: {
    maxFiles?: number;
    includeHidden?: boolean;
    ignores?: Set<string>;
  } = {},
): Promise<string[]> {
  const maxFiles = options.maxFiles ?? 5000;
  const ignores = options.ignores ?? DEFAULT_IGNORES;
  const results: string[] = [];

  async function walk(dir: string): Promise<void> {
    if (results.length >= maxFiles) return;
    const entries = await readdir(dir, { withFileTypes: true });
    for (const entry of entries) {
      if (results.length >= maxFiles) return;
      if (!options.includeHidden && entry.name.startsWith(".")) continue;
      if (ignores.has(entry.name)) continue;
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        await walk(full);
      } else if (entry.isFile()) {
        results.push(full);
      }
    }
  }

  await walk(root);
  return results;
}

export function toPosixPath(value: string): string {
  return value.split(path.sep).join("/");
}

export function slugify(value: string): string {
  const ascii = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return ascii || sha256(value).slice(0, 10);
}

export function clampText(value: string, maxLength = 20000): string {
  if (value.length <= maxLength) return value;
  return `${value.slice(0, maxLength)}\n...[truncated ${value.length - maxLength} chars]`;
}
