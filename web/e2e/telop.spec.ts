import {expect, test} from "@playwright/test";
import {keepLocal, serverUrl} from "./server";

// The Telop panel in React and its overlay on the headless app: a telop typed
// on /web/telop appears on layout/telop and is taken off again.

let pageErrors: string[] = [];

test.beforeEach(async ({page}) => {
    pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(`${page.url()}: ${error}`));
    await keepLocal(page);
});

test.afterEach(async ({request}) => {
    await request.post(serverUrl("/api/v1/telop:hide"), {data: {}});
    expect(pageErrors, "uncaught page errors").toEqual([]);
});

test("a telop is shown on the overlay and hidden", async ({page, context}) => {
    const overlay = await context.newPage();
    overlay.on("pageerror", (error) => pageErrors.push(`${overlay.url()}: ${error}`));
    await keepLocal(overlay);
    await overlay.goto(serverUrl("/layout/telop/index.html"));

    await page.goto(serverUrl("/web/telop?lng=en"));
    await expect(page).toHaveTitle("Autona Telop");
    const compose = page.getByRole("region", {name: "Type one now"});
    await compose.getByLabel("Text", {exact: true}).fill("Next match starts soon");
    await compose.getByRole("button", {name: "Show"}).click();

    const onAir = page.getByRole("region", {name: "On air"});
    await expect(onAir).toContainText("Next match starts soon");
    await expect(overlay.locator(".telop_text")).toHaveText("Next match starts soon");
    await expect(overlay.locator(".telop_box")).toBeVisible();

    await onAir.getByRole("button", {name: "Hide"}).click();
    await expect(onAir).toContainText("No telop is shown.");
    await expect(overlay.locator(".telop_box")).toBeHidden();
});
