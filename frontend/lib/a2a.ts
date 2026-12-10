// Typed Agent2Agent (A2A) client for the ATLAS-Σ analyst. Another agent, or this UI, can discover the analyst
// from its agent card and send it a question; the answer comes back as a task with a text part and a data part
// (the graph's steps, the grounding review, the metrics cited and whether a human must approve).

export type Part =
  | { kind: "text"; text: string }
  | { kind: "data"; data: AnswerData };

export type AnswerData = {
  steps: string[];
  engine: "langgraph" | "python";
  graph_version: string;
  review: { grounded: boolean; ungrounded: string[]; tool_output_clean: boolean; passed: boolean } | null;
  metrics: string[];
  needs_human_approval: boolean;
  latency_ms: number;
  tool_calls: { tool: string; args: Record<string, unknown> }[];
};

export type Task = {
  kind: "task";
  id: string;
  contextId: string;
  status: { state: "completed" | "rejected" | "failed"; timestamp: string };
  artifacts: { artifactId: string; name: string; parts: Part[] }[];
};

export type AgentCard = {
  protocolVersion: string;
  name: string;
  url: string;
  skills: { id: string; name: string; description: string; examples: string[] }[];
};

export type Answer = { state: Task["status"]["state"]; text: string; data: AnswerData | null; taskId: string };

type RpcResponse<T> = { jsonrpc: "2.0"; id: number; result?: T; error?: { code: number; message: string } };

export class A2AError extends Error {
  code: number;
  constructor(code: number, message: string) {
    super(message);
    this.code = code;
  }
}

export async function getAgentCard(baseUrl: string, init: RequestInit = {}): Promise<AgentCard> {
  const res = await fetch(`${baseUrl.replace(/\/$/, "")}/.well-known/agent-card.json`, init);
  if (!res.ok) throw new A2AError(res.status, `agent card: HTTP ${res.status}`);
  return (await res.json()) as AgentCard;
}

export function messageSendRequest(question: string, id = 1, messageId = `m-${Date.now()}`) {
  return {
    jsonrpc: "2.0" as const,
    id,
    method: "message/send" as const,
    params: { message: { role: "user" as const, messageId, parts: [{ kind: "text" as const, text: question }] } },
  };
}

export function readAnswer(task: Task): Answer {
  const parts = task.artifacts.flatMap((a) => a.parts);
  const text = parts.filter((p): p is Extract<Part, { kind: "text" }> => p.kind === "text").map((p) => p.text).join("\n");
  const data = parts.find((p): p is Extract<Part, { kind: "data" }> => p.kind === "data")?.data ?? null;
  return { state: task.status.state, text, data, taskId: task.id };
}

export async function ask(cardOrUrl: AgentCard | string, question: string, apiKey?: string): Promise<Answer> {
  const url = typeof cardOrUrl === "string" ? `${cardOrUrl.replace(/\/$/, "")}/a2a` : cardOrUrl.url;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(apiKey ? { "X-API-Key": apiKey } : {}) },
    body: JSON.stringify(messageSendRequest(question)),
  });
  if (!res.ok) throw new A2AError(res.status, `a2a: HTTP ${res.status}`);
  const body = (await res.json()) as RpcResponse<Task>;
  if (body.error) throw new A2AError(body.error.code, body.error.message);
  return readAnswer(body.result as Task);
}
