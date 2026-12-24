// The overlay layout/telop: which telop ends up on screen when shows and
// hides overtake its animations, and when its time is up. Its script is run
// against its own page with a gsap whose tweens finish when the test says.

const fs = require("fs");
const path = require("path");

const folder = path.join(__dirname, "../../../layout/telop");
const source = fs.readFileSync(path.join(folder, "index.js"), "utf8");
const html = fs.readFileSync(path.join(folder, "index.html"), "utf8");

let tweens;
let overlay;

function start() {
    tweens = [];
    document.body.innerHTML = /<body>([\s\S]*?)<script/.exec(html)[1];
    const apply = (element, vars) => {
        if (vars.opacity !== undefined) element.style.opacity = vars.opacity;
        if (vars.visibility !== undefined) element.style.visibility = vars.visibility;
    };
    const tween = (element, vars) => tweens.push(() => {
        apply(element, vars);
        vars.onComplete?.();
    });
    const gsap = {
        config: () => undefined,
        killTweensOf: () => { tweens = []; },
        fromTo: (element, from, vars) => tween(element, vars),
    };
    const load = () => ({then: (ready) => ready()});
    // eslint-disable-next-line no-new-func
    overlay = new Function("LoadEverything", "gsap", `
        var Start, Update;
        ${source}
        return {update: (telop) => Update({data: {telop}})};
    `)(load, gsap);
}

function finishAll() {
    while (tweens.length) {
        tweens.shift()();
    }
}

const onScreen = () => (document.querySelector(".telop_box").style.visibility === "visible"
    ? document.querySelector(".telop_text").textContent : null);

const show = (text, more = {}) => ({visible: true, text, subText: "", seconds: 0,
                                    shownAt: Date.now(), style: {}, ...more});
const HIDE = {visible: false, text: "kept", shownAt: 0};

beforeEach(() => {
    jest.useFakeTimers();
    start();
});

afterEach(() => jest.useRealTimers());

test("show, hide, show in a row ends on the last", async () => {
    await overlay.update(show("A"));
    await overlay.update(HIDE);
    jest.advanceTimersByTime(1);
    await overlay.update(show("B"));
    await overlay.update(show("C", {shownAt: Date.now() + 1}));
    finishAll();
    expect(onScreen()).toBe("C");

    await overlay.update(HIDE);
    await overlay.update(show("D", {shownAt: Date.now() + 2}));
    await overlay.update(HIDE);
    finishAll();
    expect(onScreen()).toBeNull();
});

test("a show is counted from when it arrives, whatever the sender's clock", async () => {
    await overlay.update(HIDE);
    await overlay.update(show("A", {seconds: 5, shownAt: Date.now() - 3600000}));
    finishAll();
    jest.advanceTimersByTime(4900);
    finishAll();
    expect(onScreen()).toBe("A");
    jest.advanceTimersByTime(200);
    finishAll();
    expect(onScreen()).toBeNull();

    // A change of style does not bring it back.
    await overlay.update(show("A", {seconds: 5, shownAt: Date.now() - 3600000 - 5100,
                                    style: {position: "top-left"}}));
    finishAll();
    expect(onScreen()).toBeNull();
});

test("on load, a telop past its time is not shown and another for the rest", async () => {
    await overlay.update(show("Old", {seconds: 5, shownAt: Date.now() - 6000}));
    finishAll();
    expect(onScreen()).toBeNull();

    start();
    await overlay.update(show("Rest", {seconds: 5, shownAt: Date.now() - 3000}));
    finishAll();
    expect(onScreen()).toBe("Rest");
    jest.advanceTimersByTime(2100);
    finishAll();
    expect(onScreen()).toBeNull();
});

test("a change of style applies without entering again; text stays text", async () => {
    const telop = show("<b>x</b>");
    await overlay.update(telop);
    finishAll();
    await overlay.update({...telop, style: {position: "top-right", size: "large",
                                            textColor: "#000000", accentColor: "red"}});

    expect(tweens).toHaveLength(0);
    expect(document.querySelector(".telop").className).toBe("telop top-right large");
    expect(document.documentElement.style.getPropertyValue("--telop-accent")).toBe("#e8b923");
    expect(onScreen()).toBe("<b>x</b>");
    expect(document.querySelector(".telop_text b")).toBeNull();
});

test("a scene OBS does not draw leaves nothing to play when it comes back", async () => {
    // No frame, so no tween ever finishes by itself.
    await overlay.update(HIDE);
    await overlay.update(show("A", {seconds: 1}));
    jest.advanceTimersByTime(3000);
    expect(onScreen()).toBeNull();
    expect(tweens).toHaveLength(0);
});

test("with no animation, a show and a hide are immediate", async () => {
    await overlay.update(show("A", {style: {animation: "none"}}));
    expect(onScreen()).toBe("A");
    await overlay.update({...HIDE, style: {animation: "none"}});
    expect(onScreen()).toBeNull();
    expect(tweens).toHaveLength(0);
});

test("a telop over while the connection was lost is not shown on reconnecting", async () => {
    const handlers = {};
    window.tshSocket = {connected: true, on: (name, call) => { handlers[name] = call; }};
    try {
        await overlay.update(HIDE);
        handlers.disconnect();
        jest.advanceTimersByTime(60000);
        handlers.connect();
        await overlay.update(show("Missed", {seconds: 5, shownAt: Date.now() - 30000}));
        finishAll();
        expect(onScreen()).toBeNull();
        await overlay.update(show("Next", {seconds: 5}));
        finishAll();
        expect(onScreen()).toBe("Next");
    } finally {
        delete window.tshSocket;
    }
});

test("a state without a telop shows nothing", async () => {
    await overlay.update(undefined);
    finishAll();
    expect(onScreen()).toBeNull();
});
