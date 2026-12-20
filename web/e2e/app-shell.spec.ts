import {APIRequestContext, expect, Page, test, WebSocketRoute} from "@playwright/test";
import {keepLocal, serverUrl} from "./server";

// The AppShell (ADR-005 S-final SF-5a-3): /web/app/<panel> on the headless
// app -- the panel's page inside the navigation, the header (the collapse
// button; the tournament, game and battle format are the Setup page's:
// setup.spec.ts) and the footer (Help & Settings, what the app is busy with).
// The headless app has no shell secret, so this is the browser's AppShell: no
// shell request is offered. Checked through text, the DOM and the API, never
// screenshots.

let pageErrors: string[] = [];

// The tests share one app: no tournament, no tournament name.
async function reset(request: APIRequestContext) {
    expect((await request.delete(serverUrl("/api/v1/tournament"))).ok())
        .toBe(true);
    expect((await request.patch(serverUrl("/api/v1/tournament/info"),
                                {data: {tournamentName: ""}})).ok()).toBe(true);
}

// What is laid out wider than the view: the page itself, a control past the
// right edge (assets.spec.ts's), a pane that scrolls sideways. Only what is
// shown. A scrollable tab row (the Stats page's: MUI Tabs variant
// "scrollable", with its arrows) scrolls sideways by design: not counted.
async function overflow(page: Page) {
    return page.evaluate(() => {
        const width = document.documentElement.clientWidth;
        const shown = (element: Element) =>
            (element as HTMLElement).offsetParent !== null
            && !element.closest(".MuiTabs-scroller");
        const problems: string[] = [];
        if (document.documentElement.scrollWidth > width) {
            problems.push(`page ${document.documentElement.scrollWidth} > ${width}`);
        }
        // A pane that scrolls sideways (its content wider than it).
        for (const element of Array.from(document.querySelectorAll(
            "[data-testid=app-content] *")).filter(shown)) {
            if (element instanceof HTMLInputElement
                || element instanceof HTMLTextAreaElement) {
                continue;
            }
            const style = getComputedStyle(element);
            if ((style.overflowX === "auto" || style.overflowX === "scroll")
                && element.scrollWidth > element.clientWidth + 1) {
                const name = element.getAttribute("aria-label")
                    || element.getAttribute("data-testid")
                    || element.className.toString().slice(0, 60);
                problems.push(`${name} scrolls sideways `
                              + `(${element.scrollWidth} > ${element.clientWidth})`);
            }
        }
        for (const element of Array.from(document.querySelectorAll(
            "button, input, textarea, .MuiChip-root, label, a")).filter(shown)) {
            const right = element.getBoundingClientRect().right;
            if (right > width + 0.5) {
                const name = element.textContent?.trim()
                    || element.getAttribute("aria-label") || element.tagName;
                problems.push(`${name} ends at ${right} > ${width}`);
            }
        }
        return problems;
    });
}

function navigation(page: Page) {
    return page.getByRole("navigation", {name: "Navigation"});
}

test.beforeEach(async ({page, request}) => {
    pageErrors = [];
    page.on("pageerror", (error) => pageErrors.push(String(error)));
    await keepLocal(page);
    await reset(request);
});

test.afterEach(async ({request}) => {
    await reset(request);
    expect(pageErrors, "uncaught page errors").toEqual([]);
});

test("the page shows inside the frame, the item highlighted", async ({page}) => {
    await page.goto(serverUrl("/web/app/setup"));

    await expect(page).toHaveTitle("Autona Setup");
    await expect(page.getByRole("region", {
        name: "Tournament (start.gg / Hivee)", exact: true})).toBeVisible();
    const current = navigation(page).getByRole("button", {name: "Setup", exact: true});
    await expect(current).toHaveAttribute("aria-current", "page");
    // The header names the tournament and the game; the controls are the page's.
    await expect(page.getByTestId("app-tournament")).toContainText("No tournament");
    await expect(page.getByTestId("app-tournament")).toContainText("No game");
    await expect(page.getByTestId("app-game")).toHaveCount(0);
    await expect(page.getByRole("button", {name: "Hide sidebar"})).toBeVisible();
    await expect(page.getByTestId("app-help")).toHaveText("Help & Settings");
});

test("the header's text opens the Setup page", async ({page}) => {
    await page.goto(serverUrl("/web/app/scoreboard"));

    await page.getByTestId("app-tournament").click();

    await expect(page).toHaveTitle("Autona Setup");
    expect(new URL(page.url()).pathname).toBe("/web/app/setup");
});

test("a long tournament name takes two lines, the rest cut", async ({page, request}) => {
    const header = page.getByTestId("app-tournament");
    const lines = (text: string) => header.getByText(text, {exact: true})
        .evaluate((el) => ({
            shown: Math.round(el.clientHeight
                / parseFloat(getComputedStyle(el).lineHeight)),
            cut: el.scrollHeight > el.clientHeight + 1,
        }));
    const rename = async (tournamentName: string) => {
        expect((await request.patch(serverUrl("/api/v1/tournament/info"),
                                    {data: {tournamentName}})).ok()).toBe(true);
        await expect(header.getByText(tournamentName, {exact: true}))
            .toBeVisible();
    };
    await page.goto(serverUrl("/web/app/setup"));

    await rename("E2E Cup");
    expect(await lines("E2E Cup")).toEqual({shown: 1, cut: false});
    await rename("E2E Winter Championship 2026");
    expect(await lines("E2E Winter Championship 2026"))
        .toEqual({shown: 2, cut: false});
    // No space to break at: it wraps all the same.
    const long = "E2E".repeat(40);
    await rename(long);
    expect(await lines(long)).toEqual({shown: 2, cut: true});
    await expect(header.getByText(long, {exact: true}))
        .toHaveAttribute("title", long);
});

test("checkboxes and radios are compact (the theme's)", async ({page}) => {
    await page.goto(serverUrl("/web/app/thumbnail"));
    await expect(page.getByRole("region", {name: "Items to show"})
        .getByRole("checkbox").first()).toBeVisible();
    await expect(page.getByRole("radiogroup", {name: "Background image"})
        .getByRole("radio").first()).toBeVisible();

    const rows = await page.locator(".MuiFormControlLabel-root").evaluateAll(
        (labels) => labels.map((label) => ({
            height: label.getBoundingClientRect().height,
            font: getComputedStyle(label.querySelector(
                ".MuiFormControlLabel-label") as Element).fontSize,
        })));
    expect(rows.length).toBeGreaterThan(3);
    for (const row of rows) {
        expect(row.height).toBeLessThanOrEqual(28);
        expect(row.font).toBe("13px");
    }
    // A radio group's heading follows its choices, an input's label does not.
    await expect(page.locator(".MuiFormLabel-root:not(.MuiInputLabel-root)")
        .first()).toHaveCSS("font-size", "13px");
    await expect(page.locator(".MuiInputLabel-root").first())
        .toHaveCSS("font-size", "14px");
});

test("a hotkey's modifiers stand apart", async ({page}) => {
    await page.goto(serverUrl("/web/app/settings"));
    const row = page.locator(".MuiStack-root", {
        has: page.locator(":scope > .MuiFormControlLabel-root")}).filter({
        hasText: "Shift"}).first();
    await expect(row).toBeVisible();

    // Each label's text ends well before the next one's box begins (a box and
    // its own text are about 6px apart).
    const gaps = await row.evaluate((el) => {
        const labels = [...el.querySelectorAll(".MuiFormControlLabel-root")];
        return labels.slice(1).map((label, index) =>
            (label.querySelector("svg") as Element).getBoundingClientRect().left
            - labels[index].getBoundingClientRect().right);
    });
    expect(gaps).toHaveLength(2);
    for (const gap of gaps) {
        expect(gap).toBeGreaterThanOrEqual(12);
    }
});

test("as the desktop's view would open it: in its language", async ({page}) => {
    await page.goto(serverUrl("/web/app/setup?desktop=1&lng=ja"));

    await expect(page.locator("html")).toHaveAttribute("lang", "ja");
    await expect(page.getByRole("navigation", {name: "ナビゲーション"})
        .getByRole("button", {name: "事前設定"}))
        .toHaveAttribute("aria-current", "page");
    await expect(page.getByTestId("app-help")).toHaveText("ヘルプ＆設定");
});

test("the navigation moves between pages without a reload", async ({page}) => {
    await page.goto(serverUrl("/web/app/setup?lng=en"));
    await expect(page).toHaveTitle("Autona Setup");
    // Gone if the page reloads.
    await page.evaluate(() => { (window as any).__sameDocument = true; });

    await navigation(page).getByRole("button", {name: "Scoreboard", exact: true}).click();
    await expect(page).toHaveTitle("Autona Scoreboard");
    expect(new URL(page.url()).pathname).toBe("/web/app/scoreboard");
    expect(new URL(page.url()).search).toBe("?lng=en");

    // What the desktop's view runs keeps the AppShell too.
    await page.evaluate(() => (window as any).autonaPanelShell.navigate("setup"));
    await expect(page).toHaveTitle("Autona Setup");
    expect(new URL(page.url()).pathname).toBe("/web/app/setup");

    // A menu page highlights no item.
    await page.getByTestId("app-help").click();
    await page.getByRole("menuitem", {name: "Settings", exact: true}).click();
    await expect(page).toHaveTitle("Autona Settings");
    expect(new URL(page.url()).pathname).toBe("/web/app/settings");
    await expect(navigation(page).locator("[aria-current]")).toHaveCount(0);

    expect(await page.evaluate(() => (window as any).__sameDocument)).toBe(true);
});

test("the footer shows the app's job from the `status` event", async ({page}) => {
    // The app's own jobs come and go too quickly to watch: one is told to
    // the page as the server would tell it (Socket.IO's event packet), with
    // a revision newer than any the app has.
    let socket: WebSocketRoute | null = null;
    let told = false;
    await page.routeWebSocket(/\/socket\.io\//, (ws) => {
        const server = ws.connectToServer();
        server.onMessage((message) => {
            if (typeof message === "string" && message.startsWith('42["status"')) {
                told = true;
            }
            ws.send(message);
        });
        socket = ws;
    });
    await page.goto(serverUrl("/web/app/setup"));
    const status = page.getByTestId("app-status");
    await expect(status).toHaveAttribute("role", "status");
    await expect.poll(() => told).toBe(true);

    socket!.send('42["status",{"revision":1000000,"jobs":[{"id":1,'
                 + '"code":"assets_load","args":{"codename":"e2e"},'
                 + '"done":1,"total":2}]}]');
    await expect(status).toHaveText("Loading game assets... (e2e)");
    await expect(status.getByRole("progressbar"))
        .toHaveAttribute("aria-valuenow", "50");

    socket!.send('42["status",{"revision":1000001,"jobs":[]}]');
    await expect(status).toHaveText("");
    await expect(status.getByRole("progressbar")).toHaveCount(0);
});

test("in a browser the Help menu has no shell request and links Discord", async ({page}) => {
    const shellRequests: string[] = [];
    page.on("request", (request) => {
        if (new URL(request.url()).pathname === "/web/shell-request") {
            shellRequests.push(request.url());
        }
    });
    await page.goto(serverUrl("/web/app/setup"));

    await page.getByTestId("app-help").click();
    const menu = page.getByRole("menu");
    await expect(menu.getByRole("menuitem", {name: "About Autona"})).toBeVisible();
    await expect(menu.getByText("Always on top")).toHaveCount(0);
    await expect(menu.getByText("Check for updates")).toHaveCount(0);
    const discord = menu.getByRole("menuitem", {name: "Join the Discord community"});
    await expect(discord).toHaveAttribute("href", "https://discord.gg/yAFAmhaUqn");
    await expect(discord).toHaveAttribute("target", "_blank");
    expect(shellRequests).toEqual([]);
});

// The pages' two-pane layouts switch on the view's width (MUI's md, 900 px),
// not the content's: beside the sidebar, the content is 196 px narrower than
// that -- 704 px at 900, 900 px at 1096.
const TWO_PANE_PAGES = ["board", "commentary", "thumbnail", "result", "top8",
                        "statsPreview", "stats", "playerBrowser"];

for (const width of [800, 900, 1000, 1096, 1280]) {
    test(`nothing is laid out past the view at ${width} px`, async ({page}) => {
        test.setTimeout(120_000);
        await page.setViewportSize({width, height: 800});
        const panels = width === 1280 ? ["setup", "scoreboard", "settings"]
            : width === 800 ? ["setup", "scoreboard", "settings", ...TWO_PANE_PAGES]
                : TWO_PANE_PAGES;
        for (const panel of panels) {
            await page.goto(serverUrl(`/web/app/${panel}`));
            await expect(page.getByTestId("app-sidebar")).toBeVisible();
            await expect(page.getByTestId("app-content")).not.toBeEmpty();
            // The page's own settling (its reads) before measuring.
            await page.waitForLoadState("networkidle");
            expect.soft(await overflow(page), panel).toEqual([]);
            const sidebar = await page.getByTestId("app-sidebar").boundingBox();
            const content = await page.getByTestId("app-content").boundingBox();
            expect(sidebar?.width).toBe(196);
            expect(Math.round((content?.x ?? 0) + (content?.width ?? 0)))
                .toBeLessThanOrEqual(width);
            expect(content?.x).toBe(196);
        }
    });
}

test("only the allowed panels are AppShell pages", async ({request}) => {
    expect((await request.get(serverUrl("/web/app/setup"))).status()).toBe(200);
    // The pages the Setup page replaced: no alias.
    expect((await request.get(serverUrl("/web/app/event"))).status()).toBe(404);
    expect((await request.get(serverUrl("/web/app/stream"))).status()).toBe(404);
    expect((await request.get(serverUrl("/web/app/elsewhere"))).status()).toBe(404);
    expect((await request.get(serverUrl("/web/app/designer"))).status()).toBe(404);
});
