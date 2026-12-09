import { expect, test } from "@playwright/test";
import { login, vesselCount } from "./helpers";

test("an operator signs in and the map fills with vessels within 5 s", async ({ page }) => {
  await login(page, "operator");
  await expect.poll(() => vesselCount(page), { timeout: 5_000 }).toBeGreaterThan(0);
  await expect(page.getByRole("status")).toHaveText("Live");
});

test("a wrong password shows an error and stays on the login page", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("E-mail").fill("operator@harbor.local");
  await page.getByLabel("Password").fill("not-the-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test("a visitor without a session is sent to the login page", async ({ page }) => {
  await page.goto("/playback");
  await expect(page).toHaveURL(/\/login$/);
});

test("searching a scenario vessel opens its panel with the data", async ({ page }) => {
  await login(page, "operator");
  await page.getByLabel("Search vessels").fill("SIM-COLLISION-A");
  await page.getByRole("list", { name: "Search results" }).getByRole("button").first().click();
  const panel = page.getByRole("region", { name: "Selected vessel" });
  await expect(panel.getByRole("heading", { name: "SIM-COLLISION-A" })).toBeVisible();
  await expect(panel.getByRole("region", { name: "Live position" })).toContainText("kn");
});
