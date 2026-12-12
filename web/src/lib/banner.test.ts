import { describe, expect, it } from "vitest";
import { bannerSeverity } from "./banner";

describe("bannerSeverity", () => {
  it("treats backend and Ollama reachability failures as errors", () => {
    expect(bannerSeverity("backend")).toBe("error");
    expect(bannerSeverity("llm_unavailable")).toBe("error");
    expect(bannerSeverity("ollama_down")).toBe("error");
    expect(bannerSeverity("rebuild_failed")).toBe("error");
  });

  it("treats missing models, index rebuild, and unknown kinds as warnings", () => {
    expect(bannerSeverity("model_not_found")).toBe("warning");
    expect(bannerSeverity("index_needs_rebuild")).toBe("warning");
    expect(bannerSeverity("unknown_problem")).toBe("warning");
    expect(bannerSeverity("")).toBe("warning");
  });
});
