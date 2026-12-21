import { spawn } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { clampText, exists, resolveInside } from "../utils/fs.ts";

export interface VerificationCheck {
  id: string;
  description: string;
  run(): Promise<{ passed: boolean; detail: string }>;
}

export interface VerificationReport {
  passed: boolean;
  checks: Array<{ id: string; passed: boolean; detail: string }>;
}

export class Verifier {
  checks: VerificationCheck[] = [];

  add(check: VerificationCheck): this {
    this.checks.push(check);
    return this;
  }

  async run(): Promise<VerificationReport> {
    const results = [];
    for (const check of this.checks) {
      try {
        const result = await check.run();
        results.push({ id: check.id, ...result });
      } catch (error) {
        results.push({
          id: check.id,
          passed: false,
          detail: error instanceof Error ? error.message : String(error),
        });
      }
    }
    return {
      passed: results.every((item) => item.passed),
      checks: results,
    };
  }
}

export function fileExistsCheck(workspace: string, relativePath: string): VerificationCheck {
  return {
    id: `file_exists:${relativePath}`,
    description: `文件存在: ${relativePath}`,
    async run() {
      const target = resolveInside(workspace, relativePath);
      return {
        passed: await exists(target),
        detail: (await exists(target)) ? "exists" : `missing ${relativePath}`,
      };
    },
  };
}

export function fileContainsCheck(
  workspace: string,
  relativePath: string,
  expected: string,
): VerificationCheck {
  return {
    id: `file_contains:${relativePath}`,
    description: `文件包含文本: ${expected}`,
    async run() {
      const target = resolveInside(workspace, relativePath);
      if (!(await exists(target))) {
        return { passed: false, detail: `missing ${relativePath}` };
      }
      const content = await readFile(target, "utf8");
      return {
        passed: content.includes(expected),
        detail: content.includes(expected) ? "matched" : `未找到 ${expected}`,
      };
    },
  };
}

function runCommand(
  command: string,
  cwd: string,
  timeoutMs = 30000,
): Promise<{ passed: boolean; detail: string }> {
  return new Promise((resolve) => {
    const child = spawn(command, {
      cwd,
      shell: true,
      windowsHide: true,
      env: { ...process.env, XIAOBA_VERIFY: "1" },
    });
    let output = "";
    let settled = false;
    const finish = (passed: boolean, detail: string) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve({ passed, detail: clampText(detail, 6000) });
    };
    const timer = setTimeout(() => {
      child.kill();
      finish(false, `timeout after ${timeoutMs}ms\n${output}`);
    }, timeoutMs);
    child.stdout.on("data", (chunk) => {
      output += String(chunk);
    });
    child.stderr.on("data", (chunk) => {
      output += String(chunk);
    });
    child.on("error", (error) => finish(false, error.message));
    child.on("close", (code) =>
      finish(code === 0, `exit_code=${code}\n${output}`),
    );
  });
}

export function commandCheck(
  workspace: string,
  command: string,
  index = 0,
): VerificationCheck {
  return {
    id: `command:${index + 1}`,
    description: command,
    async run() {
      return runCommand(command, workspace);
    },
  };
}

export function createVerifier(
  workspace: string,
  commands: string[] = [],
): Verifier {
  const verifier = new Verifier();
  commands.forEach((command, index) => {
    verifier.add(commandCheck(workspace, command, index));
  });
  return verifier;
}

export function formatVerification(report: VerificationReport): string {
  return report.checks
    .map(
      (check) =>
        `${check.passed ? "PASS" : "FAIL"} ${check.id}: ${check.detail}`,
    )
    .join("\n");
}
