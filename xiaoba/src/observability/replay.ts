import path from "node:path";
import type {
  ModelClient,
  ModelRequest,
  ModelResponse,
  RunResult,
  ToolCall,
} from "../runtime/types.ts";
import { AgentRuntime } from "../runtime/agent-runtime.ts";
import { createModelFromEnvironment } from "../model/factory.ts";
import { HeuristicMockModel } from "../model/mock.ts";
import { type TraceDocument, TraceStore } from "./trace.ts";

export interface ReplayCase {
  id: string;
  sourceRunId: string;
  task: string;
  roleId: string;
  workspace: string;
  model: string;
  verifierCommands: string[];
}

class RecordedTraceModel implements ModelClient {
  readonly name = "replay-recorded";
  responses: ModelResponse[];
  index = 0;

  constructor(trace: TraceDocument) {
    this.responses = trace.events
      .filter((event) => event.type === "model_response")
      .map((event) => ({
        content: String(event.data.content ?? ""),
        toolCalls: Array.isArray(event.data.toolCalls)
          ? (event.data.toolCalls as ToolCall[])
          : [],
      }));
  }

  async complete(_request: ModelRequest): Promise<ModelResponse> {
    const response = this.responses[this.index];
    this.index += 1;
    if (!response) {
      throw new Error("录制模型响应已耗尽");
    }
    return response;
  }
}

export async function extractReplayCase(
  traceStore: TraceStore,
  runId: string,
): Promise<ReplayCase> {
  const trace = await traceStore.load(runId);
  return {
    id: `replay-${runId}`,
    sourceRunId: runId,
    task: trace.metadata.task,
    roleId: trace.metadata.roleId,
    workspace: trace.metadata.workspace,
    model: trace.metadata.model,
    verifierCommands: trace.metadata.verifierCommands ?? [],
  };
}

export async function replayRun(
  rootDir: string,
  traceStore: TraceStore,
  runId: string,
  overrides: {
    runId?: string;
    workspace?: string;
    model?: ModelClient;
  } = {},
): Promise<RunResult> {
  const trace = await traceStore.load(runId);
  const replayCase = await extractReplayCase(traceStore, runId);
  const loweredModel = replayCase.model.toLowerCase();
  const model =
    overrides.model ??
    (loweredModel === "mock" ||
    loweredModel === "scripted" ||
    loweredModel.startsWith("benchmark-")
      ? new RecordedTraceModel(trace)
      : createModelFromEnvironment("openai"));
  const runtime = new AgentRuntime({ rootDir });
  return runtime.run({
    workspace: overrides.workspace ?? replayCase.workspace,
    task: replayCase.task,
    roleId: replayCase.roleId,
    runId: overrides.runId ?? `replay-${path.basename(runId)}-${Date.now()}`,
    model,
    modelName: replayCase.model,
    verifierCommands: replayCase.verifierCommands,
  });
}
