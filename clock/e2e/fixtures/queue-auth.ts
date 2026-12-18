// Keep this fixed-account flow independent of the worker-owned LocalFixture.
const authOrigin = "http://127.0.0.1:9099";
const accounts = "/identitytoolkit.googleapis.com/v1/accounts:";

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

export async function queueEmulatorUid(
  email: string,
  password: string,
  transport: typeof fetch = fetch,
): Promise<string> {
  async function post(action: "signUp" | "signInWithPassword") {
    if (process.env.VITE_USE_EMULATOR !== "true") {
      throw new Error("Queue fixture Auth requires VITE_USE_EMULATOR=true.");
    }
    const path = `${accounts}${action}`;
    const url = `${authOrigin}${path}?key=test-api-key`;
    const label = `Queue fixture Auth POST ${path}`;
    let response: Response;
    try {
      response = await transport(url, {
        method: "POST",
        redirect: "manual",
        signal: AbortSignal.timeout(5000),
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, returnSecureToken: true }),
      });
    } catch {
      throw new Error(`${label}: transport failed`);
    }
    const { status } = response;
    const context = `${label}: HTTP ${status}`;
    if (status !== 200 && !(action === "signUp" && status === 400)) {
      throw new Error(context);
    }
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new Error(`${context}: invalid response`);
    }
    if (!isRecord(body)) throw new Error(`${context}: invalid response`);
    return { status, context, body };
  }

  // A restarted Playwright worker can encounter the same synthetic account.
  let result = await post("signUp");
  if (result.status === 400) {
    const { error } = result.body;
    if (!isRecord(error) || error.message !== "EMAIL_EXISTS") {
      throw new Error(result.context);
    }
    result = await post("signInWithPassword");
  }

  const { localId } = result.body;
  if (
    result.body.email !== email ||
    typeof localId !== "string" ||
    !/^[A-Za-z0-9_-]{1,128}$/.test(localId)
  ) {
    throw new Error(`${result.context}: invalid account`);
  }
  return localId;
}
