import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
  type RulesTestEnvironment,
} from "@firebase/rules-unit-testing";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, it } from "vitest";

const RUN_RULES_TESTS = process.env.RUN_RULES_TESTS === "true";
const describeRules = RUN_RULES_TESTS ? describe : describe.skip;
const rules = readFileSync(resolve(__dirname, "../../../storage.rules"), "utf8");
const bucket = "vikes-match-clock-test.appspot.com";

describeRules("Firebase Storage perimeter rules", () => {
  let env: RulesTestEnvironment;
  const location = `storage-rules-${randomUUID()}`;
  const paths = {
    base: `${location}/perimeter/base.png`,
    privateAd: `${location}/largeAds/private.png`,
    overlay: `${location}/perimeter-overlays/pair/48/overlay.png`,
    anonymousWrite: `${location}/perimeter/new.png`,
    operatorWrite: `${location}/perimeter/operator.png`,
  };

  beforeAll(async () => {
    env = await initializeTestEnvironment({
      projectId: "vikes-match-clock-test",
      storage: { host: "127.0.0.1", port: 9199, rules },
    });
    await env.withSecurityRulesDisabled(async (context) => {
      await new Promise<void>((resolve, reject) => {
        context
          .storage(bucket)
          .ref(paths.base)
          .put(new Uint8Array([1, 2, 3]))
          .on("state_changed", () => undefined, reject, resolve);
      });
      await new Promise<void>((resolve, reject) => {
        context
          .storage(bucket)
          .ref(paths.privateAd)
          .put(new Uint8Array([4, 5, 6]))
          .on("state_changed", () => undefined, reject, resolve);
      });
    });
  });

  afterAll(async () => {
    if (!env) return;

    const failures: unknown[] = [];
    try {
      await env.withSecurityRulesDisabled(async (context) => {
        const storage = context.storage(bucket);
        // Include every upload target, even when setup or an assertion failed.
        await Promise.all(
          Object.values(paths).map(async (path) => {
            try {
              await storage.ref(path).delete();
            } catch (error) {
              if (
                typeof error === "object" &&
                error !== null &&
                "code" in error &&
                error.code === "storage/object-not-found"
              ) {
                return;
              }
              failures.push(
                new Error(`Could not delete ${path}`, { cause: error }),
              );
            }
          }),
        );
      });
    } catch (error) {
      failures.push(error);
    }

    try {
      await env.cleanup();
    } catch (error) {
      failures.push(error);
    }

    if (failures.length > 0) {
      throw new AggregateError(failures, "Storage rules fixture cleanup failed");
    }
  });

  it("allows anonymous reads from approved base and overlay paths", async () => {
    const storage = env.unauthenticatedContext().storage(bucket);
    await assertSucceeds(storage.ref(paths.base).getMetadata());
    await env.withSecurityRulesDisabled(async (context) => {
      await new Promise<void>((resolve, reject) => {
        context
          .storage(bucket)
          .ref(paths.overlay)
          .put(new Uint8Array([7]))
          .on("state_changed", () => undefined, reject, resolve);
      });
    });
    await assertSucceeds(storage.ref(paths.overlay).getMetadata());
  });

  it("denies anonymous writes and unrelated reads", async () => {
    const storage = env.unauthenticatedContext().storage(bucket);
    await assertFails(
      new Promise<void>((resolve, reject) => {
        storage
          .ref(paths.anonymousWrite)
          .put(new Uint8Array([8]))
          .on("state_changed", () => undefined, reject, resolve);
      }),
    );
    await assertFails(storage.ref(paths.privateAd).getMetadata());
  });

  it("keeps authenticated writes available for operators", async () => {
    const storage = env.authenticatedContext("operator-1").storage(bucket);
    await assertSucceeds(
      new Promise<void>((resolve, reject) => {
        storage
          .ref(paths.operatorWrite)
          .put(new Uint8Array([9]))
          .on("state_changed", () => undefined, reject, resolve);
      }),
    );
  });
});
