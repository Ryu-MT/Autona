import {APIRequestContext, expect, Page, test, WebSocketRoute} from "@playwright/test";
import {keepLocal, serverUrl} from "./server";

// The Commentary panel in React (ADR-005 S4b): /web/commentary on the
// headless app writes the casters through /api/v1/commentary, and the OBS
// overlay (/layout/commentators) draws them. Checked through text and the
// DOM, never screenshots.

let pageErrors: string[] = [];

function collectErrors(page: Page, name: string) {
    page.on("pageerror", (error) => pageErrors.push(`${name}: ${error}`));
}

async function commentary(request: APIRequestContext) {
    const response = await request.get(serverUrl("/api/v1/state"));
    expect(response.ok()).toBe(true);
    return (await response.json()).data?.commentary ?? {};
}

// The tests share one app: slots 1-5 start empty and hidden.
async function clearCasters(request: APIRequestContext) {
    for (const slot of ["1", "2", "3", "4", "5"]) {
        const response = await request.patch(
            serverUrl(`/api/v1/commentary/${slot}`), {data: {
                name: "", team: "", twitter: "", role: "", icon: "",
                note: "", display: false,
            }});
        expect(response.ok()).toBe(true);
    }
}

function slot(page: Page, number: string) {
    return page.getByRole("region", {name: `Slot ${number}`, exact: true});
}

test.beforeEach(async ({page, request}) => {
    pageErrors = [];
    collectErrors(page, "/web/commentary");
    await keepLocal(page);
    await clearCasters(request);
});

test.afterEach(() => {
    expect(pageErrors, "uncaught page errors").toEqual([]);
});

test("the Commentary page opens with its twelve slots and the design", async ({page}) => {
    await page.goto(serverUrl("/web/commentary"));

    await expect(page).toHaveTitle("Autona Commentary");
    await expect(slot(page, "1")).toBeVisible();
    await expect(page.getByRole("region", {name: /^Slot \d+$/})).toHaveCount(12);
    // The built-in design is selected, previewed and given to OBS.
    await expect(page.getByRole("textbox", {name: "URL for OBS"}))
        .toHaveValue(/\/layout\/commentators\/index\.html$/);
    await expect(page.getByTitle("Preview"))
        .toHaveAttribute("src", /\/layout\/commentators\/index\.html$/);
});

test("a caster typed in and shown appears on the overlay", async ({page, context, request}) => {
    const overlay = await context.newPage();
    collectErrors(overlay, "overlay");
    await keepLocal(overlay);
    await overlay.goto(serverUrl("/layout/commentators/index.html"));
    await overlay.waitForFunction(
        () => (window as any).tshSocket?.connected === true);

    await page.goto(serverUrl("/web/commentary"));
    const card = slot(page, "1");
    await card.getByRole("combobox", {name: "Name"}).fill("E2E Caster");
    await card.getByRole("textbox", {name: "Team / affiliation"}).fill("E2E Team");
    await card.getByRole("checkbox", {name: "Show on stream"}).check();

    await expect.poll(async () => (await commentary(request))["1"])
        .toMatchObject({name: "E2E Caster", team: "E2E Team", display: 1});
    await expect(overlay.locator(".caster-card .name")).toHaveText("E2E Caster");
    await expect(overlay.locator(".caster-card .team")).toHaveText("E2E Team");
});

test("the Japanese dictionary is read only for a reading that is switched on, and again if it fails", async ({page, request}) => {
    const show = async (number: string, name: string) => {
        const response = await request.patch(
            serverUrl(`/api/v1/commentary/${number}`),
            {data: {name, display: true}});
        expect(response.ok()).toBe(true);
    };
    // One file of the dictionary fails once at the network level. Before the
    // retry its ProgressEvent was left as the overlay's uncaught rejection.
    let failed = false;
    const dictionary: string[] = [];
    page.on("request", (sent) => {
        if (sent.url().includes("/include/kuromoji/")) {
            dictionary.push(sent.url());
        }
    });
    await page.route((url) => !failed
        && url.pathname === "/layout/include/kuromoji/base.dat.gz", async (route) => {
        failed = true;
        await route.abort("connectionreset");
    });

    const preview = page.frameLocator('iframe[title="Preview"]');
    const names = preview.locator(".caster-card .name");

    // As shipped (layout/settings.json) the reading is off: nothing to read it for.
    await show("1", "たろう");
    await page.goto(serverUrl("/web/commentary"));
    await expect(names).toHaveText(["たろう"]);
    await expect(preview.locator("body")).toHaveCSS("opacity", "1");
    expect(dictionary).toEqual([]);

    // Switched on: not for a name in Latin letters, then for the first Japanese
    // one, which comes while the overlay is shown.
    await page.route((url) => url.pathname === "/layout/settings.json", (route) =>
        route.fulfill({json: {japanese_transcription: {enabled: true}}}));
    await show("1", "Aya");
    await page.reload();
    await expect(names).toHaveText(["Aya"]);
    await expect(preview.locator("body")).toHaveCSS("opacity", "1");
    expect(dictionary).toEqual([]);

    await show("2", "たろう");
    await expect(names).toHaveText(["Aya", /^たろう\s*tarou$/i]);
    expect(failed).toBe(true);
    expect(dictionary.length).toBeGreaterThan(12);
});

test("display settings compact the list without losing caster data", async ({page, request}) => {
    await request.patch(serverUrl("/api/v1/commentary/1"), {data: {
        name: "Aya", team: "E2E Team", role: "Host", icon: "mic",
        note: "Final", twitter: "handle", display: true,
    }});
    await request.patch(serverUrl("/api/v1/commentary/5"), {data: {name: "Reserve"}});
    const state = (await (await request.get(serverUrl("/api/v1/state"))).json()).data;
    // The headless app has no desktop. Stub its shell probe and the plugin
    // settings write, echoing the switches to both the panel and preview.
    await page.route("**/api/v1/shell-session", route =>
        route.fulfill({json: {ok: true, data: {ticket: "e2e-only"}}}));
    const sockets: WebSocketRoute[] = [];
    await page.routeWebSocket(/\/socket\.io\//, socket => {
        socket.connectToServer();
        sockets.push(socket);
    });
    let revision = 1000000;
    await page.route("**/api/v1/plugins/taguyan.commentary/settings", route => {
        expect(route.request().method()).toBe("PATCH");
        const {card_count, ...muted} = route.request().postDataJSON().values;
        if (card_count) state.commentary_display.cardCount = Number(card_count);
        Object.assign(state.commentary_display.muted, muted);
        const packet = "42" + JSON.stringify(["program_state", {state, revision: ++revision}]);
        sockets.forEach(socket => socket.send(packet));
        return route.fulfill({json: {ok: true, data: null}});
    });

    await page.goto(serverUrl("/web/commentary"));
    const card = slot(page, "1");
    const team = card.getByRole("textbox", {name: "Team / affiliation"});
    const preview = page.frameLocator('iframe[title="Preview"]');
    const height = (number = "1") => slot(page, number).evaluate(
        el => el.getBoundingClientRect().height);
    await expect(preview.locator(".team")).toHaveText("E2E Team");
    await expect(team).toHaveValue("E2E Team");
    const full = await height();
    const lastFull = await height("12");
    await page.getByRole("button", {name: "Display settings"}).click();
    const showTeam = page.getByRole("checkbox", {name: "Team / affiliation"});
    const showName = page.getByRole("checkbox", {name: "Name", exact: true});
    await expect(showTeam).toBeChecked();
    await expect(showName).toBeChecked();
    await showTeam.uncheck();
    await expect(page.getByRole("textbox", {name: "Team / affiliation"})).toHaveCount(0);
    await expect(preview.locator(".team")).toHaveCount(0);
    await expect(preview.locator(".name")).toHaveText("Aya");
    expect(await height()).toBeLessThan(full);
    expect(await height("12")).toBeLessThan(lastFull);
    await expect(card.getByRole("checkbox", {name: "Show on stream"})).toBeChecked();
    await showName.uncheck();
    await expect(preview.locator(".name")).toHaveCount(0);
    await expect(preview.locator(".role-badges")).toHaveText("Host");
    await page.getByRole("button", {name: "Show all fields"}).click();
    await expect(showTeam).toBeChecked();
    await expect(showName).toBeChecked();
    await expect(team).toHaveValue("E2E Team");
    await expect(preview.locator(".team")).toHaveText("E2E Team");
    expect(await height()).toBe(full);
    for (const count of [4, 7, 12]) {
        await page.getByRole("combobox", {name: "Card count"}).click();
        await page.getByRole("option", {name: String(count), exact: true}).click();
        await expect(page.locator("[data-caster-card]")).toHaveCount(count);
        await expect(preview.locator(".name")).toHaveText("Aya");
        if (count > 4) {
            await expect(slot(page, "5").getByRole("combobox", {name: "Name"}))
                .toHaveValue("Reserve");
        }
    }
});

test("with four shown, a fifth cannot be checked", async ({page, request}) => {
    for (const number of ["1", "2", "3", "4"]) {
        const response = await request.patch(
            serverUrl(`/api/v1/commentary/${number}`),
            {data: {name: `Caster ${number}`, display: true}});
        expect(response.ok()).toBe(true);
    }

    await page.goto(serverUrl("/web/commentary"));

    await expect(slot(page, "4").getByRole("checkbox", {name: "Show on stream"}))
        .toBeChecked();
    await expect(slot(page, "5").getByRole("checkbox", {name: "Show on stream"}))
        .toBeDisabled();
    // And the server refuses it all the same.
    const refused = await request.patch(
        serverUrl("/api/v1/commentary/5"), {data: {display: true}});
    expect(refused.status()).toBe(409);
});

test("as the desktop's view opens it: in its language", async ({page}) => {
    await page.goto(serverUrl("/web/commentary?desktop=1&lng=ja"));

    const first = page.getByRole("region", {name: "スロット 1", exact: true});
    await expect(first).toBeVisible();
    await expect(first.getByRole("checkbox", {name: "配信に表示"})).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", "ja");
});

test("extend a single-name entry in Japanese and recall it by either spelling", async ({page, request}) => {
    const url = serverUrl("/api/v1/commentary/roster");
    const response = await request.put(url, {data: {name: "Omnaoto", role: "実況"}});
    expect(response.ok()).toBe(true);
    const {id} = (await response.json()).data.find((row: {name: string}) => row.name === "Omnaoto");
    try {
        await page.goto(serverUrl("/web/commentary?desktop=1&lng=ja"));
        await page.getByRole("button", {name: "名簿", exact: true}).click();
        const dialog = page.getByRole("dialog");
        await dialog.getByRole("button", {name: /Omnaoto/}).click();
        await expect(dialog.getByRole("textbox", {name: "英字名"})).toHaveValue("Omnaoto");
        await dialog.getByRole("textbox", {name: "日本語名"}).fill("オムナオト");
        await dialog.getByRole("button", {name: "保存", exact: true}).click();
        await expect(dialog.getByRole("button", {name: /Omnaoto.*オムナオト/})).toBeVisible();
        await page.reload();
        const name = page.getByRole("region", {name: "スロット 1", exact: true})
            .getByRole("combobox", {name: "名前", exact: true});
        await name.fill("おむ");
        await page.getByRole("option", {name: /Omnaoto/}).click();
        await expect.poll(async () => (await commentary(request))["1"])
            .toMatchObject({name: "Omnaoto", role: "実況", display: 0});
        await expect(page.locator("html")).toHaveAttribute("lang", "ja");
    } finally {
        await request.post(url + ":delete", {data: {id, confirm: true}});
    }
});

test("edit a caster and recall either name without changing visibility", async ({page, request}) => {
    await page.goto(serverUrl("/web/commentary"));
    const first = slot(page, "1");
    const name = first.getByRole("combobox", {name: "Name", exact: true});
    const roster = page.getByRole("button", {name: "Roster", exact: true});
    const dialog = page.getByRole("dialog");
    const entry = dialog.getByRole("button", {name: /オムナオ/});
    const save = dialog.getByRole("button", {name: "Save", exact: true});
    const close = dialog.getByRole("button", {name: "Close"});
    const twitter = dialog.getByRole("textbox", {name: "Twitter"});
    await roster.click();
    await dialog.getByRole("button", {name: "Add caster"}).click();
    await expect(save).toBeDisabled();
    await dialog.getByRole("textbox", {name: "Japanese name"}).fill("オムナオ");
    await dialog.getByRole("textbox", {name: "English name"}).fill("Omunao");
    await dialog.getByRole("textbox", {name: "Team / affiliation"}).fill("Club");
    await twitter.fill("@first");
    await dialog.getByRole("combobox", {name: "Role"}).fill("Host");
    await dialog.getByRole("combobox", {name: "Icon"}).click();
    await page.getByRole("option", {name: "Microphone", exact: true}).click();
    await save.click();
    await expect(entry).toContainText("@first");
    await close.click();
    await page.reload();
    await name.fill("オム");
    await page.getByRole("option", {name: /Omunao/}).click();
    await expect(first.getByRole("textbox", {name: "Twitter"})).toHaveValue("first");
    await expect.poll(async () => (await commentary(request))["1"]).toMatchObject({
        name: "オムナオ", team: "Club", twitter: "first", role: "Host", icon: "mic", display: 0,
    });

    await roster.click();
    await dialog.getByRole("textbox", {name: /Search/}).fill("OMU");
    await entry.click();
    await twitter.fill("second");
    await dialog.getByRole("radio", {name: "English name"}).check();
    await save.click();
    await expect(entry).toContainText("@second");
    await close.click();
    await expect(name).toHaveValue("オムナオ");
    await expect(first.getByRole("textbox", {name: "Twitter"})).toHaveValue("first");
    await first.getByRole("checkbox", {name: "Show on stream"}).check();
    await name.fill("omu");
    await page.getByRole("option", {name: /オムナオ/}).click();
    await expect.poll(async () => (await commentary(request))["1"]).toMatchObject({
        name: "Omunao", twitter: "second", icon: "mic", display: 1,
    });
    await roster.click();
    await entry.click();
    const remove = dialog.getByRole("button", {name: "Remove from roster"});
    await remove.click();
    await expect(dialog).toContainText("Omunao");
    await remove.click();
    await expect(dialog).toContainText("No casters yet");
    await close.click();
    await expect(name).toHaveValue("Omunao");
    await name.fill("オム");
    await expect(page.getByRole("option", {name: /Omunao/})).toHaveCount(0);
    await name.blur();
    await expect.poll(async () => (await commentary(request))["1"].name).toBe("オム");
    await clearCasters(request);
});
