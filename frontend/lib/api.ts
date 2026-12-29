import type { Case, Decision, Job, Launch, Overview } from "./types";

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

// The custom header proves the request came from this page, not another website.
const post = (body?: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json", "X-MarketTwin": "1" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const getOverview = () => request<Overview>("launches");

export const startLaunch = (launch: Launch) => request<Job>("launches", post(launch));

export const startAgain = (id: string) => request<Job>(`cases/${id}/analyse`, post());

export const getJob = (id: number) => request<Job>(`jobs/${id}`);

export const getCase = (id: string) => request<{ case: Case; decision: Decision }>(`cases/${id}`);

export const decide = (
  id: string,
  edits: { prices: Record<string, number>; removed_evidence: string[] },
  signal: AbortSignal,
) =>
  request<{ decision: Decision; explanation: string[] }>(`cases/${id}/decision`, {
    ...post(edits),
    signal,
  });
