import { expect, type Page, test } from "@playwright/test";

export const PASSWORD = process.env.E2E_PASSWORD ?? "";

/** Skip the signed-in tests when no demo password is provided (never hardcoded). */
export function requirePassword() {
  test.skip(!PASSWORD, "Set E2E_PASSWORD to the backend's DEMO_USER_PASSWORD to run signed-in tests.");
}

export async function signIn(page: Page, role: "admin" | "ops" | "engineer" | "technician" | "viewer") {
  await page.goto("/login");
  await page.getByLabel("Email").fill(`${role}@meridian.example`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).not.toHaveURL(/\/login/);
}
