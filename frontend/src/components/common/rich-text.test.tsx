import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RichText } from "./rich-text";

describe("RichText", () => {
  afterEach(cleanup);

  it("renders paragraphs, bullets, bold and italic", () => {
    const { container } = render(<RichText text={"**Diagnosis:** bearing wear\n- Vibration rising\n- _Temperature steady_"} />);
    expect(container.querySelectorAll("p")).toHaveLength(1);
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.querySelector("strong")?.textContent).toBe("Diagnosis:");
    expect(container.querySelector("em")?.textContent).toBe("Temperature steady");
  });

  it("turns [n] markers into citation buttons", () => {
    const onCite = vi.fn();
    render(<RichText text="Replace the bearing [2]." onCite={onCite} />);
    fireEvent.click(screen.getByRole("button", { name: "Source 2" }));
    expect(onCite).toHaveBeenCalledWith(2);
  });

  it("never injects HTML from model or document text", () => {
    const { container } = render(<RichText text={'<img src=x onerror="alert(1)"> <script>bad()</script>'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });
});
