import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ZoneForm } from "./ZoneForm";

describe("ZoneForm", () => {
  it("does not allow saving without a name", () => {
    render(<ZoneForm onSubmit={vi.fn()} onCancel={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Save zone" })).toBeDisabled();
  });

  it("submits the name, the type and the optional speed limit", async () => {
    const onSubmit = vi.fn();
    render(<ZoneForm onSubmit={onSubmit} onCancel={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Name"), "  Duto novo ");
    await userEvent.selectOptions(screen.getByLabelText("Type"), "channel");
    await userEvent.type(screen.getByLabelText(/Speed limit/), "8");
    await userEvent.click(screen.getByRole("button", { name: "Save zone" }));
    expect(onSubmit).toHaveBeenCalledWith({
      name: "Duto novo",
      kind: "channel",
      speed_limit_kn: 8,
    });
  });

  it("sends no speed limit when the field is empty", async () => {
    const onSubmit = vi.fn();
    render(<ZoneForm onSubmit={onSubmit} onCancel={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Name"), "Zona");
    await userEvent.click(screen.getByRole("button", { name: "Save zone" }));
    expect(onSubmit).toHaveBeenCalledWith({
      name: "Zona",
      kind: "restricted",
      speed_limit_kn: null,
    });
  });

  it("shows the API's error and can be cancelled", async () => {
    const onCancel = vi.fn();
    render(<ZoneForm onSubmit={vi.fn()} onCancel={onCancel} error="Geometry is not valid." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Geometry is not valid.");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledOnce();
  });
});
