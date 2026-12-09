import { expect, test } from "@playwright/test";
import { login } from "./helpers";

test("an admin draws a zone on the map, saves it and deletes it", async ({ page }) => {
  await login(page, "admin");
  const name = `E2E zone ${Date.now()}`;

  await page.getByRole("button", { name: "+ Draw a zone" }).click();
  const map = page.getByTestId("map");
  const box = await map.boundingBox();
  if (!box) throw new Error("map has no size");
  // An open-water triangle, away from the panels on the left and right of the map.
  const x = box.x + box.width * 0.5;
  const y = box.y + box.height * 0.7;
  await page.mouse.click(x, y);
  await page.mouse.click(x + 120, y);
  await page.mouse.click(x + 60, y + 90);
  await page.mouse.dblclick(x + 60, y + 90);

  const form = page.getByRole("form", { name: "New zone" });
  await expect(form).toBeVisible();
  await form.getByLabel("Name").fill(name);
  await form.getByRole("button", { name: "Save zone" }).click();

  const entry = page.getByText(name);
  await expect(entry).toBeVisible();

  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: `Delete zone ${name}` }).click();
  await expect(entry).toHaveCount(0);
});

test("an operator does not get the zone editor", async ({ page }) => {
  await login(page, "operator");
  await expect(page.getByRole("button", { name: "+ Draw a zone" })).toHaveCount(0);
});
