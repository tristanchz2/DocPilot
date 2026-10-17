import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { ChatMarkdown } from "../src/pages/ProjectPage/ChatMarkdown";

it("renders answer formatting while preserving chunk citations", () => {
  render(<ChatMarkdown text={'### Types of Hashes\n\n- **Cryptographic hashes** [lesson.md | Chunk #0]\n\n```python\nhash(value)\n```\n\n| Name | Use |\n| --- | --- |\n| Hash | Lookup |'} />);
  expect(screen.getByRole("heading", { level: 3, name: "Types of Hashes" })).toBeInTheDocument();
  expect(screen.getByText("Cryptographic hashes").tagName).toBe("STRONG");
  expect(screen.getByRole("listitem")).toHaveTextContent("[lesson.md | Chunk #0]");
  expect(screen.getByText("hash(value)").tagName).toBe("CODE");
  expect(screen.getByRole("table")).toBeInTheDocument();
});

it("does not execute HTML or expose javascript links from model output", () => {
  const { container } = render(<ChatMarkdown text={'<script>alert(1)</script>\n\n[click](javascript:alert%281%29)'} />);
  expect(container.querySelector("script")).toBeNull();
  expect(container.querySelector('a[href^="javascript:"]')).toBeNull();
});
