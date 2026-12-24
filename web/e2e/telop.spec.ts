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

test("its own window follows the list, and is not loaded again", async ({page, request}) => {
    await page.goto(serverUrl("/web/telop?lng=en"));
    const open = page.getByRole("button", {name: "Open in a separate window"});
    const [popup] = await Promise.all([page.waitForEvent("popup"), open.click()]);
    popup.on("pageerror", (error) => pageErrors.push(`${popup.url()}: ${error}`));
    await popup.setViewportSize({width: 360, height: 800});
    const compose = popup.getByRole("region", {name: "Type one now"});
    await compose.getByLabel("Text", {exact: true}).fill("Half typed");
    expect(await popup.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

    // Registered in the main page: listed in the window, what is typed kept.
    const main = page.getByRole("region", {name: "Type one now"});
    await main.getByLabel("Text", {exact: true}).fill("From the main page");
    await main.getByRole("button", {name: "Add to the list"}).click();
    await expect(popup.getByText("From the main page")).toBeVisible();

    // The opener loaded again has lost its reference: the same window still.
    await page.reload();
    await open.click();
    await expect(popup.getByText("From the main page")).toBeVisible();
    await expect(compose.getByLabel("Text", {exact: true})).toHaveValue("Half typed");
    expect(page.context().pages()).toHaveLength(2);

    const {data} = await (await request.get(serverUrl("/api/v1/telop"))).json();
    for (const {id} of data.items) {
        await request.post(serverUrl("/api/v1/telop/items:delete"),
                           {data: {id, confirm: true}});
    }
});

// ── the YouTube comments ── (nothing here asks YouTube: there is no key)

const COMMENTS = "/api/v1/telop/comments";

test("without an API key the comments start with how to get one, and ask nothing", async (
    {page, request}) => {
    await page.goto(serverUrl("/web/telop?lng=en"));
    await page.getByRole("tab", {name: "YouTube comments"}).click();
    await expect(page.getByRole("region", {name: "YouTube API key"})).toBeVisible();
    await expect(page.getByRole("region", {name: "Reading comments"})).toHaveCount(0);

    await request.post(serverUrl(`${COMMENTS}:start`), {data: {url: "https://youtu.be/abcdefghijk"}});
    await expect(page.getByText("No API key is saved.")).toBeVisible();
    const {data} = await (await request.get(serverUrl(COMMENTS))).json();
    expect(data).toMatchObject({status: "error", code: "key_missing", usedUnits: 0});
    await request.post(serverUrl(`${COMMENTS}:stop`), {data: {}});
});

test("in a narrow window the comments fit, and no row moves under a finger", async (
    {page, request}) => {
    // The server's own answer, with comments it has not read.
    const {data} = await (await request.get(serverUrl(COMMENTS))).json();
    const comment = (index: number) => ({
        id: `c${index}`, videoId: "abcdefghijk", author: `Viewer ${index}`,
        text: `Comment ${index} ${"x".repeat(index % 5 ? 0 : 150)}`,
        publishedAt: "2026-12-24T10:00:00Z", afterPause: index > 20 && index < 24});
    let count = 30;
    let candidates = [comment(1), comment(2)];
    await page.route((url) => url.pathname === COMMENTS, (route) => route.fulfill({json: {
        ok: true, data: {
            ...data, version: count * 10 + candidates.length, changed: true, status: "running", gap: true, keySet: true,
            video: {id: "abcdefghijk", title: "Finals"}, candidates,
            comments: Array.from({length: count}, (_, index) => comment(index))}}}));
    await page.setViewportSize({width: 360, height: 800});
    await page.goto(serverUrl("/web/telop?window=1&lng=ja"));
    await page.getByRole("tab", {name: "YouTube コメント"}).click();
    const list = page.getByRole("region", {name: "コメント一覧"});
    const box = list.getByTestId("comment-box");
    const last = list.locator("li[data-id=c29]");
    // The box is below the fold of a window this small.
    await box.evaluate((element) => element.scrollIntoView({block: "end"}));
    await expect(last).toBeInViewport();
    expect(await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    expect(await box.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);

    // Another one comes while the pointer is on the last, and a telop goes on
    // air above: it stays where it was.
    await last.hover();
    const before = await last.boundingBox();
    count = 31;
    await request.post(serverUrl("/api/v1/telop:show"), {data: {text: "On air ".repeat(20)}});
    await expect(page.getByRole("region", {name: "配信中"})).toContainText("On air");
    await expect(list.getByRole("button", {name: "最新へ（新着 1 件）"})).toBeVisible();
    await expect(list.locator("li[data-id=c30]")).toHaveCount(0);
    expect(await last.boundingBox()).toEqual(before);
    // The pointer away, it follows.
    await page.mouse.move(0, 0);
    await expect(list.locator("li[data-id=c30]")).toBeInViewport();

    // Scrolled back it stays, until the latest are asked for.
    await box.evaluate((element) => { element.scrollTop = 0; });
    const first = list.locator("li[data-id=c0]");
    await expect(first).toBeInViewport();
    count = 32;
    await expect(list.getByRole("button", {name: "最新へ（新着 1 件）"})).toBeVisible();
    await expect(first).toBeInViewport();
    await list.getByRole("button", {name: "最新へ（新着 1 件）"}).click();
    await expect(list.locator("li[data-id=c31]")).toBeInViewport();

    // A candidate deleted under the pointer: the next does not take its place.
    const picked = page.getByRole("region", {name: "コメント候補"});
    const next = picked.locator("li[data-id=c2]");
    await picked.locator("li[data-id=c1]").hover();
    const there = await next.boundingBox();
    candidates = [comment(2)];
    await expect(picked.getByText("削除されました")).toBeVisible();
    expect(await next.boundingBox()).toEqual(there);
    await page.mouse.move(0, 0);
    await expect(picked.locator("li[data-id=c1]")).toHaveCount(0);
});
