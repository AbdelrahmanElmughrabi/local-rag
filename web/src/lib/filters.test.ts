import { describe, expect, it } from "vitest";
import {
  createSaveQueue,
  datePresets,
  filterLabel,
  filterSummary,
  isActive,
  MAX_DATE,
  MIN_DATE,
  normalize,
  rangeError,
  settleInvalidDraft,
  toggleValue,
  visibleOptions,
} from "./filters";
import type { Filters } from "./types";

const empty: Filters = { tags: [], folders: [], date_from: null, date_to: null };

describe("isActive and normalize", () => {
  it("treats null and empty filters as inactive and normalizes them to null", () => {
    expect(isActive(null)).toBe(false);
    expect(isActive(empty)).toBe(false);
    expect(normalize(null)).toBeNull();
    expect(normalize(empty)).toBeNull();
    expect(normalize({ tags: [], folders: [], date_from: "", date_to: "" })).toBeNull();
  });

  it("detects active filters and preserves non-empty fields", () => {
    const f: Filters = { tags: ["project"], folders: [], date_from: null, date_to: null };
    expect(isActive(f)).toBe(true);
    expect(normalize(f)).toEqual(f);

    const byDate: Filters = { tags: [], folders: [], date_from: "2026-11-01", date_to: null };
    expect(isActive(byDate)).toBe(true);
    expect(normalize(byDate)).toEqual(byDate);
  });
});

describe("filterLabel and filterSummary", () => {
  it("shows 'Filters' and empty summary when nothing is active", () => {
    expect(filterLabel(null)).toBe("Filters");
    expect(filterLabel(empty)).toBe("Filters");
    expect(filterSummary(null)).toBe("");
  });

  it("shows the single value directly for one tag, one folder, or one date range", () => {
    expect(filterLabel({ ...empty, tags: ["project"] })).toBe("#project");
    expect(filterLabel({ ...empty, folders: ["Projects"] })).toBe("Projects/");
    expect(filterLabel({ ...empty, date_from: "2026-11-01" })).toBe("since 2026-11-01");
    expect(filterLabel({ ...empty, date_to: "2026-11-30" })).toBe("until 2026-11-30");
    expect(filterLabel({ ...empty, date_from: "2026-11-01", date_to: "2026-11-30" })).toBe(
      "from 2026-11-01 to 2026-11-30",
    );
  });

  it("counts each tag, each folder, and the date range as one", () => {
    const combined: Filters = {
      tags: ["project"],
      folders: ["Projects"],
      date_from: "2026-11-01",
      date_to: "2026-11-30",
    };
    expect(filterLabel(combined)).toBe("3 filters");
    expect(filterSummary(combined)).toBe("#project · Projects/ · from 2026-11-01 to 2026-11-30");

    const sinceOnly: Filters = {
      tags: ["project"],
      folders: ["Projects"],
      date_from: "2026-11-01",
      date_to: null,
    };
    expect(filterSummary(sinceOnly)).toBe("#project · Projects/ · since 2026-11-01");

    const twoTags: Filters = { ...empty, tags: ["project", "work"] };
    expect(filterLabel(twoTags)).toBe("2 filters");
    expect(filterSummary(twoTags)).toBe("#project · #work");
  });
});

describe("toggleValue", () => {
  it("adds missing values and removes existing ones without mutating", () => {
    const orig = ["a", "b"];
    expect(toggleValue(orig, "c")).toEqual(["a", "b", "c"]);
    expect(toggleValue(orig, "a")).toEqual(["b"]);
    expect(orig).toEqual(["a", "b"]);
  });
});

describe("datePresets", () => {
  it("computes local YYYY-MM-DD dates inclusive of today with to=null", () => {
    const today = new Date(2026, 2, 10, 14, 30); // 2026-03-10 local
    expect(datePresets(today)).toEqual([
      { label: "Last 7 days", from: "2026-03-04", to: null },
      { label: "Last 30 days", from: "2026-02-09", to: null },
      { label: "This year", from: "2026-01-01", to: null },
    ]);
  });
});

describe("visibleOptions", () => {
  const opts = [
    { name: "project", count: 5 },
    { name: "project/ai", count: 2 },
    { name: "garden", count: 3 },
  ];

  it("filters case-insensitively by substring", () => {
    expect(visibleOptions(opts, [], "PROJ")).toEqual([
      { name: "project", count: 5 },
      { name: "project/ai", count: 2 },
    ]);
  });

  it("keeps selected values listed even when missing from options", () => {
    const res = visibleOptions(opts, ["archived"], "");
    expect(res.map((o) => o.name)).toContain("archived");
    expect(res.find((o) => o.name === "archived")?.count).toBe(0);
    expect(visibleOptions(opts, ["archived"], "ARCH").map((o) => o.name)).toEqual(["archived"]);
  });
});

describe("rangeError", () => {
  it("returns an error when from > to and null otherwise", () => {
    expect(rangeError(null)).toBeNull();
    expect(rangeError({ ...empty, date_from: "2026-11-01", date_to: null })).toBeNull();
    expect(rangeError({ ...empty, date_from: null, date_to: "2026-11-01" })).toBeNull();
    expect(rangeError({ ...empty, date_from: "2026-11-01", date_to: "2026-11-01" })).toBeNull();
    expect(rangeError({ ...empty, date_from: "2026-11-01", date_to: "2026-11-10" })).toBeNull();
    expect(rangeError({ ...empty, date_from: "2026-11-10", date_to: "2026-11-01" })).toBeTruthy();
  });

  it("rejects dates outside 1900-01-01..9999-12-31 including half-typed years", () => {
    expect(MIN_DATE).toBe("1900-01-01");
    expect(MAX_DATE).toBe("9999-12-31");
    expect(rangeError({ ...empty, date_from: "1900-01-01", date_to: "9999-12-31" })).toBeNull();
    expect(rangeError({ ...empty, date_from: "0002-01-01", date_to: null })).toBeTruthy();
    expect(rangeError({ ...empty, date_from: "1899-12-31", date_to: null })).toBeTruthy();
    expect(rangeError({ ...empty, date_from: "20261-01-01", date_to: null })).toBeTruthy();
    expect(rangeError({ ...empty, date_from: null, date_to: "0002-05-01" })).toBeTruthy();
    expect(rangeError({ ...empty, date_from: null, date_to: "20261-05-01" })).toBeTruthy();
  });
});

describe("settleInvalidDraft", () => {
  it("keeps saved dates while preserving changed tags and folders", () => {
    const saved: Filters = { tags: ["a"], folders: ["Work"], date_from: "2026-03-01", date_to: "2026-03-10" };
    const draft: Filters = { tags: ["a", "b"], folders: ["Work"], date_from: "2026-03-20", date_to: "2026-03-10" };
    expect(settleInvalidDraft(draft, saved)).toEqual({
      next: { tags: ["a", "b"], folders: ["Work"], date_from: "2026-03-01", date_to: "2026-03-10" },
      changed: true,
    });
  });

  it("reports changed=false when only dates differed", () => {
    const saved: Filters = { tags: ["a"], folders: [], date_from: "2026-03-01", date_to: "2026-03-10" };
    const draft: Filters = { tags: ["a"], folders: [], date_from: "2026-03-20", date_to: "2026-03-10" };
    expect(settleInvalidDraft(draft, saved)).toEqual({
      next: saved,
      changed: false,
    });
  });
});

describe("createSaveQueue", () => {
  it("runs saves in order and only applies the latest result", async () => {
    const started: string[] = [];
    const resolvers: Array<() => void> = [];
    const saved: string[] = [];
    const errors: unknown[] = [];

    const queue = createSaveQueue<string, string>(
      (v) =>
        new Promise((resolve) => {
          started.push(v);
          resolvers.push(() => resolve(`saved:${v}`));
        }),
      (res) => saved.push(res),
      (err) => errors.push(err),
    );

    const p1 = queue.enqueue("first");
    const p2 = queue.enqueue("second");
    await Promise.resolve();

    expect(started).toEqual(["first"]);
    resolvers[0]();
    await p1;
    await Promise.resolve();

    expect(saved).toEqual([]); // stale result ignored while second is pending
    expect(started).toEqual(["first", "second"]);

    resolvers[1]();
    await p2;

    expect(saved).toEqual(["saved:second"]);
    expect(errors).toEqual([]);
  });

  it("reports an error when the latest save fails", async () => {
    const errors: unknown[] = [];
    const queue = createSaveQueue<string, string>(
      async () => {
        throw new Error("boom");
      },
      () => {},
      (err) => errors.push(err),
    );

    await queue.enqueue("x");
    expect(errors).toHaveLength(1);
    expect((errors[0] as Error).message).toBe("boom");
  });

  it("idle() resolves immediately when empty and waits for all queued saves", async () => {
    const resolvers: Array<() => void> = [];
    const queue = createSaveQueue<string, string>(
      (v) =>
        new Promise((resolve) => {
          resolvers.push(() => resolve(`saved:${v}`));
        }),
      () => {},
      () => {},
    );

    await expect(queue.idle()).resolves.toBeUndefined();

    const p1 = queue.enqueue("first");
    let settled = false;
    const idlePromise = queue.idle().then(() => {
      settled = true;
    });
    await Promise.resolve();
    expect(settled).toBe(false);

    // Enqueue a second save while idle() is still waiting.
    void queue.enqueue("second");
    resolvers[0]();
    await p1;
    await Promise.resolve();
    expect(settled).toBe(false);

    resolvers[1]();
    await idlePromise;
    expect(settled).toBe(true);
  });

  it("idle() rejects when the last pending save fails, and resolves once settled or superseded", async () => {
    const resolvers: Array<{ resolve: () => void; reject: (e: Error) => void }> = [];
    const queue = createSaveQueue<string, string>(
      () =>
        new Promise((resolve, reject) => {
          resolvers.push({ resolve: () => resolve("ok"), reject });
        }),
      () => {},
      () => {},
    );

    // Earlier failure superseded by later success -> idle() resolves.
    const p1 = queue.enqueue("bad");
    void queue.enqueue("good");
    const idle1 = queue.idle();
    await Promise.resolve();
    resolvers[0].reject(new Error("first failed"));
    await p1;
    await Promise.resolve();
    resolvers[1].resolve();
    await expect(idle1).resolves.toBeUndefined();

    // Last pending save fails -> idle() rejects.
    void queue.enqueue("bad-last");
    const idle2 = queue.idle();
    await Promise.resolve();
    resolvers[2].reject(new Error("last failed"));
    await expect(idle2).rejects.toThrow("last failed");

    // Once settled with nothing pending, a future idle() resolves.
    await expect(queue.idle()).resolves.toBeUndefined();
  });

  it("tracks version() on enqueue and busy() while saves are pending", async () => {
    const resolvers: Array<{ resolve: () => void; reject: (e: Error) => void }> = [];
    let busyInError: boolean | null = null;
    const queue = createSaveQueue<string, string>(
      () =>
        new Promise((resolve, reject) => {
          resolvers.push({ resolve: () => resolve("ok"), reject });
        }),
      () => {},
      () => {
        busyInError = queue.busy();
      },
    );

    expect(queue.version()).toBe(0);
    expect(queue.busy()).toBe(false);

    const p1 = queue.enqueue("a");
    expect(queue.version()).toBe(1);
    expect(queue.busy()).toBe(true);

    const p2 = queue.enqueue("b");
    expect(queue.version()).toBe(2);
    expect(queue.busy()).toBe(true);

    await Promise.resolve();
    resolvers[0].resolve();
    await p1;
    expect(queue.busy()).toBe(true);

    await Promise.resolve();
    resolvers[1].reject(new Error("fail"));
    await p2;
    expect(queue.busy()).toBe(false);
    // Inside onError, pending is already 0 so a triggered reload takes the server's filters.
    expect(busyInError).toBe(false);
    expect(queue.version()).toBe(2);
  });
});
