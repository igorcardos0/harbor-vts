import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// The collision scenario needs a few minutes of simulated traffic to produce its first alert.
const FIRST_ALERT_MS = 4 * 60_000;

test.describe("alerts", () => {
  test.setTimeout(FIRST_ALERT_MS + 60_000);

  test("an operator sees a collision alert and acknowledges it", async ({ page }) => {
    await login(page, "operator");
    const panel = page.getByRole("region", { name: "Alerts" });
    await expect(panel.getByText("Collision risk").first()).toBeVisible({
      timeout: FIRST_ALERT_MS,
    });

    const acknowledged = panel.getByText("✓ Acknowledged");
    const before = await acknowledged.count();
    await panel.getByRole("button", { name: "Acknowledge" }).first().click();
    await expect(acknowledged).toHaveCount(before + 1);
  });

  test("a viewer sees the alerts but has no Acknowledge button", async ({ page }) => {
    await login(page, "viewer");
    const panel = page.getByRole("region", { name: "Alerts" });
    await expect(panel.getByText("Collision risk").first()).toBeVisible({
      timeout: FIRST_ALERT_MS,
    });
    await expect(panel.getByRole("button", { name: "Locate" }).first()).toBeVisible();
    await expect(panel.getByRole("button", { name: "Acknowledge" })).toHaveCount(0);
  });
});
