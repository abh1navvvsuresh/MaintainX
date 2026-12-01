import { describe, expect, it, vi } from "vitest";

import { ApiError, request } from "./api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("request", () => {
  it("builds the query string and skips empty values", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, { ok: true }));
    await request("/alerts", { query: { machine: "P-104", status: "", limit: 5, severity: null } });
    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/alerts?machine=P-104&limit=5");
    expect(init?.credentials).toBe("same-origin");
    expect(init?.method).toBe("GET");
  });

  it("sends JSON bodies with a content type", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(200, {}));
    await request("/work-orders/1/decision", { method: "POST", body: { decision: "approve" } });
    const init = fetchMock.mock.calls[0][1];
    expect(init?.headers).toEqual({ "Content-Type": "application/json" });
    expect(init?.body).toBe(JSON.stringify({ decision: "approve" }));
  });

  it("surfaces the API error envelope", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      json(403, { error: { code: "forbidden", message: "Engineers only" } }),
    );
    const error = await request("/agents/executions/1/review").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, code: "forbidden", message: "Engineers only" });
  });

  it("reports a network failure distinctly", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(request("/health")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("returns undefined for 204 responses", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    await expect(request("/knowledge/documents/3", { method: "DELETE" })).resolves.toBeUndefined();
  });
});
