import type { ModelClient } from "../runtime/types.ts";
import { HeuristicMockModel } from "./mock.ts";
import { OpenAICompatibleModel } from "./openai.ts";

export function createModelFromEnvironment(
  mode = process.env.XIAOBA_MODEL ?? "mock",
): ModelClient {
  const normalized = mode.toLowerCase();
  if (normalized === "mock" || normalized === "offline") {
    return new HeuristicMockModel();
  }
  if (normalized === "openai" || normalized === "compatible") {
    return new OpenAICompatibleModel();
  }
  throw new Error(`未知模型模式: ${mode}`);
}
