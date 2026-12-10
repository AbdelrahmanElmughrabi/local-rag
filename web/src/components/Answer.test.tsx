import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Answer } from "./Answer";
import type { Citation, Vault } from "../lib/types";

const vault: Vault = {
  id: "v1",
  name: "Notes",
  description: "",
  path: "/vault",
  added_at: "",
  last_sync: null,
  note_count: 1,
  sync_progress: null,
};

const vaults = new Map([[vault.id, vault]]);

const cite = (number: number, heading_path = ["Stack"]): Citation => ({
  number,
  vault_id: "v1",
  path: "Projects/Weather Station.md",
  title: "Weather Station",
  heading_path,
});

function renderAnswer(text: string, citations: Citation[] = [cite(1)], streaming = false): string {
  return renderToStaticMarkup(
    <Answer text={text} mode="grounded" citations={citations} notFound={false} vaultById={vaults} streaming={streaming} />,
  );
}

describe("Answer Markdown rendering", () => {
  it("renders Markdown with clickable citations and code blocks", () => {
    const md = [
      "## Summary",
      "",
      "Uses **Python** and `arr[1]` [1, 2]. See [docs](https://example.com).",
      "",
      "```python",
      "x = items[1]",
      "```",
    ].join("\n");

    const html = renderAnswer(md, [cite(1, ["Weather Station", "Stack"])]);

    expect(html).toContain("<h2>Summary</h2>");
    expect(html).toContain("<strong>Python</strong>");
    expect(html).toContain("<code>arr[1]</code>");
    expect(html).toContain('<pre><code class="language-python">x = items[1]\n</code></pre>');
    expect(html).toContain('<a href="https://example.com" target="_blank" rel="noreferrer">docs</a>');

    const expectedHref = "obsidian://open?path=" + encodeURIComponent("/vault/Projects/Weather Station.md#Stack");
    expect(html).toContain(`<a class="cite" href="${expectedHref}" title="Open in Obsidian: Weather Station › Stack">1</a>`);
    expect(html).toContain('<sup class="cite missing">2</sup>');
    expect(html).toContain(`<li value="1"><a href="${expectedHref}" title="Open in Obsidian">Weather Station › Stack</a>`);
  });

  it("renders GFM tables and strips raw HTML", () => {
    const html = renderAnswer("| Key | Val |\n| --- | --- |\n| A | B [1] |\n\n<script>alert(1)</script>");
    expect(html).toContain("<table>");
    expect(html).toContain("<td>B <a class=\"cite\"");
    expect(html).not.toContain("<script>");
  });

  it("does not crash on partial Markdown while streaming", () => {
    const partials = ["**unclosed", "```python\nx = [1", "| a | b |\n| -", "[1"];
    for (const p of partials) {
      expect(() => renderAnswer(p, [], true)).not.toThrow();
    }
  });
});
