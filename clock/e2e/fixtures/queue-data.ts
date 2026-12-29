// The queue suite owns fixed emulator data and installs the actual rules.
// Keep its owner requests separate from the worker-scoped fixture lifecycle.
export const queueProject = "vikes-match-clock-test";
export const queueVenue = "audit243-a";
const database = "http://127.0.0.1:9000";
const objects = `http://127.0.0.1:9199/v0/b/${queueProject}.appspot.com/o`;

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export function queueData(transport: typeof fetch = fetch) {
  async function request(
    method: string,
    url: string,
    label: string,
    body?: string | Uint8Array<ArrayBuffer>,
  ): Promise<unknown> {
    if (process.env.VITE_USE_EMULATOR !== "true") {
      throw new Error("Queue fixture requires VITE_USE_EMULATOR=true.");
    }
    const context = `Queue fixture ${method} ${label}`;
    let response: Response;
    try {
      response = await transport(url, {
        method,
        body,
        headers: {
          Authorization: "Bearer owner",
          "Content-Type": method === "POST" ? "image/png" : "application/json",
        },
        redirect: "manual",
        signal: AbortSignal.timeout(5000),
      });
    } catch {
      throw new Error(`${context}: transport failed`);
    }
    const status = `${context}: HTTP ${response.status}`;
    if (!response.ok) throw new Error(status);
    try {
      return await response.json();
    } catch {
      throw new Error(`${status}: invalid response`);
    }
  }

  return {
    async rest(method: "GET" | "PUT" | "PATCH", path: string, data?: unknown) {
      if (
        path !== ".settings/rules" &&
        !/^(auth|locations|states|audit)(\/[A-Za-z0-9_-]+)+$/.test(path)
      ) {
        throw new Error("Invalid queue fixture database path.");
      }
      return request(
        method,
        `${database}/${path}.json?ns=${queueProject}`,
        path,
        JSON.stringify(data),
      );
    },
    async upload(path: string, png: Uint8Array<ArrayBuffer>) {
      if (!/^[a-z]+\/[A-Za-z0-9_-]+\.png$/.test(path)) {
        throw new Error("Invalid queue fixture Storage path.");
      }
      const name = `${queueVenue}/${path}`;
      const result = await request(
        "POST",
        `${objects}?name=${encodeURIComponent(name)}`,
        name,
        png,
      );
      if (!isRecord(result) || result.name !== name) {
        throw new Error(`Queue fixture POST ${name}: invalid upload receipt`);
      }
    },
    async storageObjects() {
      const prefix = `${queueVenue}/`;
      const label = `Storage ${prefix}`;
      const result = await request(
        "GET",
        `${objects}?prefix=${encodeURIComponent(prefix)}`,
        label,
      );
      if (
        !isRecord(result) ||
        !Array.isArray(result.items) ||
        (result.nextPageToken != null && result.nextPageToken !== "")
      ) {
        throw new Error(`Queue fixture GET ${label}: incomplete list`);
      }
      return result.items
        .map((item: unknown) => {
          if (
            !isRecord(item) ||
            typeof item.name !== "string" ||
            !item.name.startsWith(prefix)
          ) {
            throw new Error(`Queue fixture GET ${label}: invalid object`);
          }
          const { name, generation, size } = item;
          return { name, generation, size };
        })
        .sort((a, b) => a.name.localeCompare(b.name));
    },
  };
}
