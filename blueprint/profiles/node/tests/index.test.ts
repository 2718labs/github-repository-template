import { describe, expect, it } from "vitest";

import { hello } from "../src/index.js";

describe("hello", () => {
  it("greets a normal name", () => {
    expect(hello("Ada")).toBe("Hello, Ada!");
  });

  it("preserves Unicode input", () => {
    expect(hello("星")).toBe("Hello, 星!");
  });
});
