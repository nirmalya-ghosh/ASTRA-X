import { test, expect } from "@playwright/test";
test.use({
  channel: "chrome",
  viewport: { width: 1440, height: 1080 },
  video: process.env.RECORD_DEMO ? "on" : "off",
  baseURL: "http://127.0.0.1:3000",
  launchOptions: { args: ["--enable-unsafe-swiftshader"] },
});
test("synthetic run through visual inspection and review", async ({ page }) => {
  const pause = async (ms: number) => {
    if (process.env.RECORD_DEMO) await page.waitForTimeout(ms);
  };
  async function capture(name: string) {
    if (!process.env.RECORD_DEMO) return;
    await pause(1300);
    await page.screenshot({ path: "../docs/" + name + ".png" });
    await pause(2000);
  }
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (e) => {
    if (e.type() === "error") console.error(e.text().slice(0, 250));
  });
  await page.goto("/detection");
  await pause(2000);
  await page.getByText("Try sample observation").click();
  await page.getByText("Review this run").click({ timeout: 20000 });
  await expect(page.locator('a[href^="/inspector/"]')).toHaveCount(6);
  await pause(2000);
  await page.locator('a[href^="/inspector/"]').first().click();
  await expect(page.locator("canvas").first()).toBeVisible();
  await capture("inspector");
  await page.getByLabel("Review", { exact: true }).selectOption("flagged");
  await page.getByText("Save review", { exact: true }).click();
  await expect(page.getByText("Review saved")).toBeVisible();
  await expect(page.getByText("Experimental classifier")).toBeVisible();
  await expect(page.getByText(/Aperture flux/)).toBeVisible();
  await pause(1500);
  await page.goto("/mission-control");
  await expect(page.getByText(/Live · CPU/)).toBeVisible();
  await pause(2000);
  await page.goto("/benchmarks");
  await expect(page.getByRole("rowheader", { name: "Fusion" })).toBeVisible();
  await capture("benchmark");
  await page.goto("/solar");
  await expect(page.locator("canvas").first()).toBeVisible();
  await capture("solar");
  await page.getByLabel("Playback").selectOption("3");
  await pause(4000);
  expect(errors).toEqual([]);
});
