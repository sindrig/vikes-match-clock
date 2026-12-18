import {
  assertLocalFixtureUrl,
  record,
  requireEmulatorSelection,
} from "./local-fixture";

export async function queueEmulatorUid(
  email: string,
  password: string,
  transport: typeof fetch = fetch,
): Promise<string> {
  async function post(action: "signUp" | "signInWithPassword") {
    requireEmulatorSelection();
    const path = `/identitytoolkit.googleapis.com/v1/accounts:${action}`;
    const url = `http://127.0.0.1:9099${path}?key=test-api-key`;
    assertLocalFixtureUrl(url);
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
    try {
      const body = record(await response.json());
      return { status, context, body };
    } catch {
      throw new Error(`${context}: invalid response`);
    }
  }

  // A restarted Playwright worker can encounter the same synthetic account.
  let result = await post("signUp");
  if (result.status === 400) {
    const { error } = result.body;
    if (
      typeof error !== "object" ||
      error === null ||
      !("message" in error) ||
      error.message !== "EMAIL_EXISTS"
    ) {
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
