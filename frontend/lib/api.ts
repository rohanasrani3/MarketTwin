import type { Case, Decision } from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(
      typeof body?.detail === "string"
        ? body.detail
        : "Can't reach the MarketTwin server. Check that the backend is running.",
    );
  }
  return response.json();
}

export const getScenarios = () => request<{ id: string; name: string }[]>("scenarios");

export const getCase = (id: string) => request<{ case: Case; decision: Decision }>(`cases/${id}`);

export const decide = (
  id: string,
  edits: { prices: Record<string, number>; removed_evidence: string[] },
  signal: AbortSignal,
) =>
  request<{ decision: Decision; explanation: string[] }>(`cases/${id}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(edits),
    signal,
  });
