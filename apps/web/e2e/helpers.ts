import { expect, type Page } from "@playwright/test";

export type Role = "viewer" | "operator" | "admin";

/** Signs in through the real login form, using the demo account button. */
export async function login(page: Page, role: Role): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: new RegExp(`^${role}`, "i") }).click();
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Search and filters" })).toBeVisible();
}

interface StoreHandle {
  __vesselStore?: { size: number; values(): Iterable<{ lat: number; lon: number }> };
}

/** How many vessels the map holds right now (the dev build exposes the store for this). */
export const vesselCount = (page: Page): Promise<number> =>
  page.evaluate(() => (window as unknown as StoreHandle).__vesselStore?.size ?? 0);

/** A number that changes whenever any vessel moves. */
export const positionSignature = (page: Page): Promise<number> =>
  page.evaluate(() => {
    const store = (window as unknown as StoreHandle).__vesselStore;
    let sum = 0;
    for (const v of store?.values() ?? []) sum += v.lat * 1000 + v.lon;
    return sum;
  });
