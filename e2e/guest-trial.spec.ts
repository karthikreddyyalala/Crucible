import { expect, test, type Page } from "@playwright/test";

const box = (page: Page) => page.getByRole("textbox", { name: "Your answer" });

async function toPushback(page: Page) {
  await page.goto("/");
  await page.getByRole("link", { name: "Try one question" }).click();
  await page.getByRole("button", { name: /Software Engineer/ }).click();
  await box(page).fill("We made our deploys a lot faster.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("How much faster, do you have a number?")).toBeVisible();
}

test("home page to a finished plan with no login and no extra clicks", async ({ page }) => {
  await toPushback(page);
  await box(page).fill("From 25 minutes to 6.");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("list", { name: "After this answer" })).toBeVisible();
  await expect(page.getByText("Aimed at a weak spot").first()).toBeVisible();
  await expect(page).toHaveURL(/\/try$/);
});

test("a refresh keeps the conversation and carries on", async ({ page }) => {
  await toPushback(page);
  await page.reload();
  await expect(page.getByText("We made our deploys a lot faster.")).toBeVisible();
  await box(page).fill("From 25 minutes to 6.");
  await page.getByRole("button", { name: "Send" }).click();
  await page.reload();
  await expect(page.getByRole("list", { name: "After this answer" })).toBeVisible();
});

test("works with the keyboard only", async ({ page }) => {
  await page.goto("/try");
  const role = page.getByRole("button", { name: /Software Engineer/ });
  await role.focus();
  await page.keyboard.press("Enter");
  for (const [text, reply] of [["Faster deploys.", "How much faster"], ["25 to 6.", "Give me a moment"]]) {
    await expect(box(page)).toBeFocused();
    await page.keyboard.type(text);
    await page.keyboard.press("ControlOrMeta+Enter");
    await expect(page.getByRole("log")).toContainText(reply);
  }
  await expect(page.getByRole("region", { name: "Results" })).toBeFocused();
});

for (const width of [375, 1280]) {
  test(`no sideways scroll at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 760 });
    const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await page.goto("/try");
    await page.getByRole("button", { name: /Software Engineer/ }).waitFor();
    expect(await overflow()).toBeLessThanOrEqual(0);
    await page.getByRole("button", { name: "See a recorded example" }).click();
    await page.getByRole("list", { name: "After this answer" }).scrollIntoViewIfNeeded();
    expect(await overflow()).toBeLessThanOrEqual(0);
  });
}

test("the trace never covers the results", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/try");
  await page.getByRole("button", { name: "See a recorded example" }).click();
  const results = page.getByRole("region", { name: "Results" });
  await page.getByRole("list", { name: "After this answer" }).scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  const trace = await page.locator("details").boundingBox();
  const box = await results.boundingBox();
  expect(trace!.y + trace!.height).toBeLessThanOrEqual(box!.y);
});
