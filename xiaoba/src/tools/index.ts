import { ToolManager } from "../runtime/tool-manager.ts";
import { createFilesystemTools } from "./filesystem.ts";
import { createShellTool } from "./shell.ts";

export function createDefaultToolManager(): ToolManager {
  const manager = new ToolManager();
  for (const tool of createFilesystemTools()) manager.register(tool);
  manager.register(createShellTool());
  return manager;
}
