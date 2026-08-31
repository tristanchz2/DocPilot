import { describe, expect, it } from "vitest";
import { apiError } from "../src/main";

describe("apiError", () => {
  it("falls back when there is no payload", () => {
    expect(apiError(null, "fallback")).toBe("fallback");
    expect(apiError({}, "fallback")).toBe("fallback");
  });

  it("uses a plain string detail", () => {
    expect(apiError({ detail: "Email is already registered" }, "fallback")).toBe("Email is already registered");
  });

  it("unwraps the first validation error and strips the pydantic prefix", () => {
    const payload = { detail: [{ msg: "Value error, Password must contain a number" }] };
    expect(apiError(payload, "fallback")).toBe("Password must contain a number");
  });

  it("falls back on an unexpected detail shape", () => {
    expect(apiError({ detail: { nested: true } }, "fallback")).toBe("fallback");
    expect(apiError({ detail: [] }, "fallback")).toBe("fallback");
  });
});
