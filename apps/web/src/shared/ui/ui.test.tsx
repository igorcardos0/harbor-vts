import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Button } from "./Button";
import { SeverityBadge, severityStyle } from "./SeverityBadge";
import { TextField } from "./TextField";

describe("SeverityBadge", () => {
  it("says the severity in words and symbol, not only colour", () => {
    render(<SeverityBadge severity="high" />);
    expect(screen.getByText(/HIGH/)).toBeInTheDocument();
    expect(screen.getByText("▲")).toHaveAttribute("aria-hidden", "true");
  });
  it("falls back to info for an unknown severity", () => {
    expect(severityStyle("catastrophic").label).toBe("INFO");
  });
});

describe("Button", () => {
  it("shows the busy label, is disabled and says it is busy", () => {
    render(
      <Button busy busyLabel="Saving…">
        Save
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Saving…" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("aria-busy", "true");
  });
  it("is type=button by default, so it never submits a form by accident", () => {
    render(<Button>Go</Button>);
    expect(screen.getByRole("button")).toHaveAttribute("type", "button");
  });
});

describe("TextField", () => {
  it("connects the label to the input", () => {
    render(<TextField label="Name" />);
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
  });
  it("announces the error with the field", () => {
    render(<TextField label="Name" error="Required." />);
    const input = screen.getByLabelText("Name");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Required.");
  });
});
