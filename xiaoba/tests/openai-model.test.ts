import assert from "node:assert/strict";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import test from "node:test";
import { OpenAICompatibleModel } from "../src/model/openai.ts";

function readBody(request: IncomingMessage): Promise<string> {
  return new Promise((resolve) => {
    let body = "";
    request.on("data", (chunk) => {
      body += String(chunk);
    });
    request.on("end", () => resolve(body));
  });
}

test("openai-compatible adapter sends tools and decodes function calling", async () => {
  let received: Record<string, unknown> | undefined;
  const server = createServer(
    async (request: IncomingMessage, response: ServerResponse) => {
      assert.equal(request.url, "/v1/chat/completions");
      assert.equal(request.headers.authorization, "Bearer test-key");
      received = JSON.parse(await readBody(request)) as Record<string, unknown>;
      response.writeHead(200, { "content-type": "application/json" });
      response.end(
        JSON.stringify({
          choices: [
            {
              message: {
                content: null,
                tool_calls: [
                  {
                    id: "call-1",
                    type: "function",
                    function: {
                      name: "read_file",
                      arguments: JSON.stringify({ path: "README.md" }),
                    },
                  },
                ],
              },
            },
          ],
          usage: { prompt_tokens: 20, completion_tokens: 8 },
        }),
      );
    },
  );
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  try {
    const address = server.address();
    assert.ok(address && typeof address === "object");
    const model = new OpenAICompatibleModel({
      apiKey: "test-key",
      baseUrl: `http://127.0.0.1:${address.port}/v1`,
      model: "test-model",
    });
    const response = await model.complete({
      messages: [
        { role: "system", content: "system prompt" },
        { role: "user", content: "read README" },
      ],
      tools: [
        {
          name: "read_file",
          description: "read a file",
          parameters: {
            type: "object",
            properties: { path: { type: "string" } },
            required: ["path"],
          },
        },
      ],
    });
    assert.equal(received?.model, "test-model");
    assert.equal((received?.tools as unknown[]).length, 1);
    assert.equal(response.toolCalls[0]?.name, "read_file");
    assert.deepEqual(response.toolCalls[0]?.arguments, { path: "README.md" });
    assert.equal(response.usage?.inputTokens, 20);
  } finally {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});
