import { expect, test } from "@playwright/test";
import { login, positionSignature, vesselCount } from "./helpers";

test("playback: load the last 15 minutes, play at 10x, the vessels move", async ({ page }) => {
  await login(page, "operator");
  await page.getByRole("link", { name: "Playback" }).click();
  await expect(page).toHaveURL(/\/playback$/);
  await expect(page.getByText("Choose a range")).toBeVisible();

  await page.getByLabel("Time range").selectOption({ label: "Last 15 min" });
  await page.getByRole("button", { name: "Load" }).click();
  const slider = page.getByLabel("Playback position");
  await expect(slider).toBeEnabled();

  // Jump close to the end, where even a freshly started stack has history, and play from there.
  const end = Number(await slider.getAttribute("max"));
  await slider.fill(String(end - 30));
  await expect.poll(() => vesselCount(page)).toBeGreaterThan(0);

  await page.getByRole("group", { name: "Speed" }).getByRole("button", { name: "10x" }).click();
  const before = await positionSignature(page);
  await page.getByRole("button", { name: "Play" }).click();
  await expect.poll(() => positionSignature(page), { timeout: 5_000 }).not.toBe(before);

  await page.getByRole("button", { name: "Pause" }).click();
  await expect(page.getByRole("button", { name: "Play" })).toBeVisible();
});
