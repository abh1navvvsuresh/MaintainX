import { expect, test } from "@playwright/test";

import { requirePassword, signIn } from "./helpers";

test("unauthenticated visitors are sent to the sign-in page", async ({ page }) => {
  await page.goto("/alerts");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByLabel("Email")).toBeVisible();
});

test("wrong password shows an error and stays on sign-in", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("viewer@meridian.example");
  await page.getByLabel("Password").fill("definitely-not-the-password");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByText(/invalid|incorrect/i).first()).toBeVisible();
});

test.describe("signed in", () => {
  requirePassword();

  test("dashboard shows the guided demo and the simulated-data notice", async ({ page }) => {
    await signIn(page, "viewer");
    await page.goto("/");
    await expect(page.getByText("Guided demo")).toBeVisible();
    await expect(page.getByText(/equipment data is simulated/i)).toBeVisible();
  });

  test("main operations pages render without errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await signIn(page, "engineer");
    for (const [path, heading] of [
      ["/alerts", /alert/i],
      ["/agents", /agent/i],
      ["/work-orders", /work order/i],
      ["/analytics/reports", /report/i],
      ["/calendar", /calendar/i],
    ] as const) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(heading);
    }
    expect(errors).toEqual([]);
  });

  test("viewer cannot reach admin settings", async ({ page }) => {
    await signIn(page, "viewer");
    await page.goto("/admin/settings");
    await expect(page.getByText(/administrator|not allowed|permission|access/i).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /save/i })).toHaveCount(0);
  });

  test("copilot answers with listed sources", async ({ page }) => {
    await signIn(page, "engineer");
    await page.goto("/copilot");
    await page.getByRole("button", { name: "Why is P-104 flagged?" }).click();
    await expect(page.getByText(/^Sources$/i).first()).toBeVisible({ timeout: 30_000 });
  });
});
