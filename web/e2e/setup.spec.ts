import path from "node:path";
import {APIRequestContext, expect, Page, test} from "@playwright/test";
import {keepLocal, serverUrl} from "./server";

// The Setup page in React: /web/setup on the headless app, the page that took
// in the 大会情報 panel (ADR-005 S4g), the 配信設定 panel (S4e) and the
// AppShell header's battle format. It writes through /api/v1 (the tournament,
// its details, its colours, its icon / banner, the battle format, the stream
// channels and thumbnail), and core does the work (TournamentService,
// TournamentInfoService, ColorService, TournamentMediaService, StreamService).
// Nothing here reaches start.gg: no tournament is loaded. Checked through
// text, the DOM and the API, never screenshots.

// A real PNG of the repository (a small flag), chosen as the banner.
const PNG = path.resolve(__dirname, "..", "..", "assets", "country_flag",
                         "jp.png");

async function tournamentInfo(request: APIRequestContext) {
    const response = await request.get(serverUrl("/api/v1/state"));
    expect(response.ok()).toBe(true);
    return (await response.json()).data?.tournamentInfo ?? {};
}

async function tournamentUrl(request: APIRequestContext) {
    const response = await request.get(serverUrl("/api/v1/tournament"));
    expect(response.ok()).toBe(true);
    return (await response.json()).data.url;
}

// The tests share one app: no tournament, empty details, Autona's colours,
// icon and (no) banner.
async function resetEvent(request: APIRequestContext) {
    expect((await request.delete(serverUrl("/api/v1/tournament"))).ok())
        .toBe(true);
    await expect.poll(() => tournamentUrl(request)).toBe("");
    expect((await request.patch(serverUrl("/api/v1/tournament/info"), {
        data: {tournamentName: "", eventName: "", address: "",
               numEntrants: 0},
    })).ok()).toBe(true);
    expect((await request.patch(serverUrl("/api/v1/colors/tournament"),
                                {data: {reset: true}})).ok()).toBe(true);
    expect((await request.delete(serverUrl("/api/v1/tournament/media"))).ok())
        .toBe(true);
}

async function stream(request: APIRequestContext) {
    const response = await request.get(serverUrl("/api/v1/state"));
    expect(response.ok()).toBe(true);
    return (await response.json()).data?.stream ?? {};
}

// The tests share one app: no saved channel, no destination, the default
// thumbnail options.
async function resetStream(request: APIRequestContext) {
    const listed = await request.get(serverUrl("/api/v1/stream/channels"));
    expect(listed.ok()).toBe(true);
    const count = (await listed.json()).data.channels.length;
    for (let index = count - 1; index >= 0; index--) {
        const response = await request.delete(
            serverUrl(`/api/v1/stream/channels/${index}`));
        expect(response.ok()).toBe(true);
    }
    expect((await request.put(serverUrl("/api/v1/stream"),
                              {data: {url: ""}})).ok()).toBe(true);
    expect((await request.put(serverUrl("/api/v1/stream/thumbnail/options"), {
        data: {source: "banner", style: "center", overlayOrgIcon: false},
    })).ok()).toBe(true);
}

async function addChannel(page: Page, name: string, url: string) {
    await page.getByRole("button", {name: "Add", exact: true}).click();
    const dialog = page.getByRole("dialog", {name: "Add a stream channel"});
    await dialog.getByRole("textbox", {name: "Channel name"}).fill(name);
    await dialog.getByRole("textbox", {name: "URL"}).fill(url);
    await dialog.getByRole("button", {name: "Save"}).click();
    await expect(dialog).toBeHidden();
}

async function battleFormat(request: APIRequestContext) {
    const response = await request.get(serverUrl("/api/v1/battle-format"));
    expect(response.ok()).toBe(true);
    return (await response.json()).data.format;
}

async function setFormat(request: APIRequestContext, format: string) {
    expect((await request.put(serverUrl("/api/v1/battle-format"),
                              {data: {format}})).ok()).toBe(true);
}

test.describe("the page", () => {
    let pageErrors: string[] = [];

    test.beforeEach(async ({page, request}) => {
        pageErrors = [];
        page.on("pageerror", (error) => pageErrors.push(`/web/setup: ${error}`));
        await keepLocal(page);
        await resetEvent(request);
        await resetStream(request);
        await setFormat(request, "singles");
    });

    test.afterEach(async ({request}) => {
        await setFormat(request, "singles");
        expect(pageErrors, "uncaught page errors").toEqual([]);
    });

    test("a match tweet template previews, persists and resets without changing tournament data", async ({page, request}) => {
        const path = serverUrl("/api/v1/scoreboards/1/post?template=1");
        const original = (await (await request.get(path)).json()).data;
        const {templates, overrides} = original.editor;
        try {
            await page.goto(serverUrl("/web/setup"));
            const card = page.getByRole("region", {name: "Match tweet", exact: true});
            const template = card.getByRole("textbox", {name: "Tweet template"});
            await expect(template).toHaveValue(templates["1"]);
            await card.getByRole("textbox", {name: "Tournament name"}).fill("Autona Cup");
            await template.fill("🔴 ");
            await card.getByRole("button", {name: "Insert Tournament name"}).click();
            await expect(template).toHaveValue("🔴 {{tournament.name}}");
            await expect(card.getByText("🔴 Autona Cup", {exact: true})).toBeVisible();
            const format = card.getByRole("combobox", {name: "Template format"});
            await format.click();
            await page.getByRole("option", {name: "Team", exact: true}).click();
            await expect(template).toHaveValue(templates["2"]);
            await template.fill("Team match");
            await format.click();
            await page.getByRole("option", {name: "1v1", exact: true}).click();
            await expect(template).toHaveValue("🔴 {{tournament.name}}");
            const save = card.getByRole("button", {name: "Save", exact: true});
            await save.click();
            await expect(save).toBeDisabled();
            await expect.poll(async () => (await (await request.get(path)).json()).data.text)
                .toBe("🔴 Autona Cup");
            const teamPath = serverUrl("/api/v1/scoreboards/2/post");
            expect((await (await request.get(teamPath)).json()).data.text).toBe("Team match");
            await page.reload();
            await expect(template).toHaveValue("🔴 {{tournament.name}}");
            await card.getByRole("button", {name: "Use automatic Tournament name"}).click();
            await template.fill("");
            await save.click();
            await expect(template).toHaveValue(templates["1"]);
            await expect.poll(async () => (await (await request.get(path)).json()).data.text)
                .toBe(original.text);
        } finally {
            await request.patch(serverUrl("/api/v1/settings/post-template"),
                                {data: {templates, overrides}});
        }
    });

    test("the Setup page opens with its cards in order, the stream's under its heading", async ({page}) => {
        await page.goto(serverUrl("/web/setup"));

        await expect(page).toHaveTitle("Autona Setup");
        const names = ["Tournament (start.gg / Hivee)", "Battle format",
                       "Tournament details", "Tournament colors",
                       "Tournament icon / banner", "Destination",
                       "Stream title", "Stream org icon / thumbnail",
                       "Stream thumbnail", "Match tweet"];
        for (const name of names) {
            await expect(page.getByRole("region", {name, exact: true}))
                .toBeVisible();
        }
        await expect(page.getByRole("heading", {name: "Stream channels"}))
            .toBeVisible();
        expect(await page.getByRole("region").evaluateAll(
            (regions) => regions.map((region) => region.getAttribute("aria-label"))))
            .toEqual(names);
    });

    test("the battle format switched on the page is the app's", async ({page, request}) => {
        await page.goto(serverUrl("/web/setup"));
        const group = page.getByRole("group", {name: "Battle format"});
        await expect(group.getByRole("button", {name: "1v1"}))
            .toHaveAttribute("aria-pressed", "true");

        await group.getByRole("button", {name: "Team"}).click();
        await expect.poll(() => battleFormat(request)).toBe("team");
        await expect(group.getByRole("button", {name: "Team"}))
            .toHaveAttribute("aria-pressed", "true");

        // Switched elsewhere: followed (the `battle_format` notice).
        await setFormat(request, "crew");
        await expect(group.getByRole("button", {name: "Crew"}))
            .toHaveAttribute("aria-pressed", "true");
    });

    test("a game picked is POST /game; the games are the headless app's list stubbed", async ({page}) => {
        const sent: unknown[] = [];
        await page.route("**/api/v1/games", (route) => route.fulfill({
            status: 200, contentType: "application/json",
            body: JSON.stringify({ok: true, data: {
                zeta: {name: "Zeta Fighters"}, alpha: {name: "Alpha Brawl"}}}),
        }));
        // Not the headless app's: it has no such game (404).
        await page.route("**/api/v1/game", (route) => {
            if (route.request().method() !== "POST") {
                return route.continue();
            }
            sent.push(route.request().postDataJSON());
            return route.fulfill({
                status: 202, contentType: "application/json",
                body: JSON.stringify({ok: true, data: {accepted: true}})});
        });
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {name: "Tournament details",
                                               exact: true});

        await card.getByRole("combobox", {name: "Game"}).click();
        await expect(page.getByRole("option")).toHaveText(
            ["No game selected", "Alpha Brawl", "Zeta Fighters"]);
        await page.getByRole("option", {name: "Zeta Fighters"}).click();

        await expect.poll(() => sent).toEqual([{codename: "zeta"}]);
    });

    test("the details typed on the page are the tournament info in the state", async ({page, request}) => {
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {name: "Tournament details",
                                               exact: true});

        await card.getByRole("textbox", {name: "Tournament name"}).fill("E2E Cup");
        await card.getByRole("textbox", {name: "Event name"}).fill("Singles");
        await card.getByRole("textbox", {name: "Venue"}).fill("Tokyo");
        await card.getByRole("textbox", {name: "Entrants"}).fill("64");
        await card.getByLabel("Date", {exact: true}).fill("2026-11-03");

        await expect.poll(async () => {
            const info = await tournamentInfo(request);
            return [info.tournamentName, info.eventName, info.address,
                    info.numEntrants, info.startAtDate];
        }).toEqual(["E2E Cup", "Singles", "Tokyo", 64, "2026-11-03"]);

        // Not a count: refused on the page, the state left as it was.
        await card.getByRole("textbox", {name: "Entrants"}).fill("6x");
        await expect(page.getByText("Enter a whole number from 0 to 999999."))
            .toBeVisible();
        expect((await tournamentInfo(request)).numEntrants).toBe(64);
    });

    test("a tournament colour picked on the page, then the defaults again", async ({page, request}) => {
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {name: "Tournament colors",
                                               exact: true});

        await card.getByLabel("Theme color").fill("#123456");
        await expect.poll(async () =>
            String((await tournamentInfo(request)).themeColor).toLowerCase())
            .toBe("#123456");

        await card.getByRole("button", {name: "Back to the default colors"}).click();
        await expect.poll(async () => {
            const info = await tournamentInfo(request);
            return [String(info.themeColor).toLowerCase(),
                    String(info.accentColor).toLowerCase()];
        }).toEqual(["#181b21", "#f0a500"]);
        await expect(card.getByLabel("Theme color")).toHaveValue("#181b21");
    });

    test("a banner chosen on the page is saved and shown, and set back once confirmed", async ({page, request}) => {
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {name: "Tournament icon / banner",
                                               exact: true});
        const banner = card.getByRole("img", {name: "Tournament banner"});
        await expect(banner).toHaveAttribute(
            "src", /\/assets\/thumbnail_base\/default_banner\.png$/);
        await expect(card.getByText("The default banner")).toBeVisible();

        await page.getByTestId("event-media-banner-file").setInputFiles(PNG);

        await expect.poll(async () => (await tournamentInfo(request)).bannerVersion)
            .toBeGreaterThan(0);
        await expect(banner).toHaveAttribute(
            "src", /\/user_data\/tournament_banner\.png\?v=\d+$/);
        // Served: the saved PNG is what the preview draws.
        await expect.poll(() => banner.evaluate(
            (image: HTMLImageElement) => image.complete && image.naturalWidth))
            .toBeGreaterThan(0);
        await expect(card.getByText("The default banner")).toBeHidden();

        await card.getByRole("button", {name: "Back to Autona's own"}).click();
        const confirm = page.getByRole("dialog");
        await confirm.getByRole("button", {name: "Set back"}).click();

        await expect.poll(async () => (await tournamentInfo(request)).bannerVersion)
            .toBe(0);
        await expect(banner).toHaveAttribute(
            "src", /\/assets\/thumbnail_base\/default_banner\.png$/);
    });

    test("a URL that is no start.gg event's is refused; disconnecting asks first", async ({page, request}) => {
        expect((await request.patch(serverUrl("/api/v1/tournament/info"),
                                    {data: {tournamentName: "E2E Cup"}})).ok())
            .toBe(true);
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {
            name: "Tournament (start.gg / Hivee)", exact: true});
        const url = card.getByRole("textbox", {name: "Tournament URL"});

        await url.fill("https://example.invalid/not-an-event");
        await card.getByRole("button", {name: "Set (with the icon / banner)"})
            .click();
        await expect(page.getByText(/^Enter the URL of a start\.gg event/))
            .toBeVisible();
        expect(await tournamentUrl(request)).toBe("");

        await card.getByRole("button", {name: "Disconnect", exact: true}).click();
        const confirm = page.getByRole("dialog",
                                       {name: "Disconnect from the tournament"});
        await confirm.getByRole("button", {name: "Disconnect", exact: true}).click();

        await expect(url).toHaveValue("");
        await expect.poll(async () => (await tournamentInfo(request)).tournamentName)
            .toBe("");
    });

    test("the tournament is the state's: a clear is not polled for", async ({page, request}) => {
        // S4g review M1 / M3: the page used to read GET /api/v1/tournament every
        // second after its set / clear. Its buttons are busy until the state
        // (over Socket.IO) reaches the revision the 202 named.
        const reads: string[] = [];
        page.on("request", (sent) => {
            if (new URL(sent.url()).pathname === "/api/v1/tournament") {
                reads.push(sent.method());
            }
        });
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {
            name: "Tournament (start.gg / Hivee)", exact: true});
        const url = card.getByRole("textbox", {name: "Tournament URL"});
        const disconnect = card.getByRole("button", {name: "Disconnect",
                                                     exact: true});
        const before = (await tournamentInfo(request)).load.revision;
        await url.fill("https://example.invalid/typed");

        await disconnect.click();
        await page.getByRole("dialog", {name: "Disconnect from the tournament"})
            .getByRole("button", {name: "Disconnect", exact: true}).click();

        await expect(url).toHaveValue("");
        await expect.poll(async () => (await tournamentInfo(request)).load)
            .toEqual({status: "idle", error: "", revision: before + 1});
        await expect(disconnect).toBeEnabled();
        expect(reads).toEqual(["DELETE"]);
    });

    test("channels added and chosen on the page are the destination in the state", async ({page, request}) => {
        await page.goto(serverUrl("/web/setup"));
        const main = "https://example.invalid/e2e-main";
        const sub = "https://example.invalid/e2e-sub";

        // An added channel becomes the destination, as in the Qt panel.
        await addChannel(page, "E2E Main", main);
        await expect.poll(async () => (await stream(request)).url).toBe(main);
        await addChannel(page, "E2E Sub", sub);
        await expect.poll(async () => (await stream(request)).url).toBe(sub);

        const select = page.getByRole("combobox", {name: "Stream channel"});
        await select.click();
        await page.getByRole("option", {name: "E2E Main"}).click();

        await expect.poll(async () => (await stream(request)).url).toBe(main);
        await expect(select).toHaveText("E2E Main");
        await expect(page.getByRole("textbox", {name: "Destination URL"}))
            .toHaveValue(main);
        const saved = await request.get(serverUrl("/api/v1/stream/channels"));
        expect((await saved.json()).data.channels).toEqual([
            {name: "E2E Main", url: main}, {name: "E2E Sub", url: sub}]);
    });

    test("a made thumbnail is previewed and can be copied as an image", async ({page}) => {
        // This PC's page is a secure context: the copy is offered. The
        // clipboard's write is stubbed in the page (the machine's own
        // clipboard is left alone, S4e review); what it is handed is recorded.
        await page.addInitScript(() => {
            const handed: string[][] = [];
            (window as unknown as {__clipboardWrites: string[][]})
                .__clipboardWrites = handed;
            Object.defineProperty(navigator.clipboard, "write", {
                configurable: true,
                value: async (items: ClipboardItem[]) => {
                    for (const item of items) {
                        const types = [...item.types];
                        const blobs = await Promise.all(
                            types.map((type) => item.getType(type)));
                        handed.push([...types,
                                     ...blobs.map((blob) => `${blob.type}:${blob.size > 0}`)]);
                    }
                },
            });
        });
        await page.goto(serverUrl("/web/setup"));
        const card = page.getByRole("region", {name: "Stream thumbnail", exact: true});

        await card.getByRole("button", {name: "Make the stream thumbnail"}).click();

        // No tournament loaded: the bundled default banner, center-cropped.
        await expect(card.getByRole("status"))
            .toHaveText(/^Saved: out\/stream\/thumbnail_banner_center_\d{8}_\d{6}\.jpg$/);
        const preview = card.getByRole("img", {name: "Stream thumbnail preview"});
        await expect(preview).toHaveAttribute(
            "src", /\/out\/stream\/thumbnail_banner_center_\d{8}_\d{6}\.jpg\?v=\d+$/);
        await expect.poll(() => preview.evaluate(
            (image: HTMLImageElement) => image.complete && image.naturalWidth))
            .toBe(1920);

        await card.getByRole("button", {name: "Copy the thumbnail to the clipboard"})
            .click();
        await expect(page.getByText("Copied the thumbnail to the clipboard"))
            .toBeVisible();
        // One item, the JPEG made a PNG (the only image type ClipboardItem
        // takes).
        const handed = await page.evaluate(() =>
            (window as unknown as {__clipboardWrites: string[][]})
                .__clipboardWrites);
        expect(handed).toEqual([["image/png", "image/png:true"]]);
    });

    test("as the desktop's view opens it: in its language", async ({page}) => {
        await page.goto(serverUrl("/web/setup?desktop=1&lng=ja"));

        await expect(page).toHaveTitle("Autona 事前設定");
        await expect(page.getByRole("region", {name: "大会（start.gg / Hivee）",
                                               exact: true}))
            .toBeVisible();
        await expect(page.getByRole("region", {name: "対戦形式", exact: true}))
            .toBeVisible();
        await expect(page.getByRole("region", {name: "配信先", exact: true}))
            .toBeVisible();
        await expect(page.locator("html")).toHaveAttribute("lang", "ja");
    });
});
