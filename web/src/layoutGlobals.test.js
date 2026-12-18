// The overlays' own loads, in layout/include/globals.js (a plain script every
// layout loads; it cannot be imported, so its functions are read out of it as
// stateDelta.test.js reads applyDelta).
//
// What they keep from happening: a request that fails at the network level
// (the CI runner's E2E, a server still starting) left LoadEverything()'s
// promise rejected with the failed script's error event, or with the Japanese
// dictionary request's ProgressEvent, which no layout catches -- an uncaught
// "Event" / "ProgressEvent", and an overlay that never starts. And the
// dictionary's load, most of a second of the page's thread, on every layout that
// shows no reading -- or, once it waits for the first Japanese name, that name
// written over the ones of an update that came later.

const source = require("fs").readFileSync(
    require("path").join(__dirname, "../../layout/include/globals.js"), "utf8");

function declaration(name) {
    const found = new RegExp(
        `(?:async )?function ${name}\\([\\s\\S]*?\\r?\\n\\}\\r?\\n`).exec(source);
    if (!found) {
        throw new Error(`${name} is not in globals.js`);
    }
    return found[0];
}

function constant(name) {
    const found = new RegExp(`var ${name} = (\\d+);`).exec(source);
    if (!found) {
        throw new Error(`${name} is not in globals.js`);
    }
    return Number(found[1]);
}

const ATTEMPTS = constant("TSH_LOAD_ATTEMPTS");

// The functions, with the globals they read. No wait between the tries. The
// overlay has started (gsap's time scale), so an update is its Update alone.
function overlay({Kuroshiro, KuromojiAnalyzer, settings = {}, Update} = {}) {
    // eslint-disable-next-line no-new-func
    return new Function("Kuroshiro", "KuromojiAnalyzer", "tsh_settings", "_", "Update", `
        const gsap = {globalTimeline: {timeScale: () => 1}};
        var TSH_LOAD_ATTEMPTS = ${ATTEMPTS};
        var TSH_LOAD_RETRY_MS = 0;
        function TSHLayoutPath(path) { return "../" + path; }
        // Transcript's cache lives beside it in globals.js.
        const TRANSCRIPT_CACHE_MAX = 500;
        const transcriptCache = new Map();
        let tshKuroshiroLoad = null;
        let tshUpdateHold = null;
        ${declaration("TSHRetryLoad")}
        ${declaration("TSHLoadScript")}
        ${declaration("LoadKuroshiro")}
        ${declaration("TSHNeedKuroshiro")}
        ${declaration("Transcript")}
        ${declaration("UpdateWrapper")}
        return {TSHRetryLoad, TSHLoadScript, LoadKuroshiro, Transcript,
                UpdateWrapper};
    `)(Kuroshiro, KuromojiAnalyzer, settings,
       {defaultsDeep: (value, defaults) => ({...defaults, ...(value || {})})},
       Update);
}

// Kuroshiro and its analyzer as the libraries behave: an init that fails
// leaves the instance uninitialised. `failures` analyzers fail to read the
// dictionary, with the request's ProgressEvent, before one reads it; `read` is
// what reading it waits for.
function kuroshiroWith(failures, read = Promise.resolve()) {
    const analyzers = [];
    class KuromojiAnalyzer {
        constructor(options) {
            this.options = options;
            analyzers.push(this);
        }

        init() {
            return analyzers.length <= failures
                ? Promise.reject(new ProgressEvent("error"))
                : read;
        }
    }
    class Instance {
        static Util = {hasJapanese: (text) => /[\u3040-\u30ff]/.test(text)};

        async convert(text) {
            return `[${text}]`;
        }

        async init(analyzer) {
            if (this.analyzer) {
                throw new Error("Kuroshiro has already been initialized.");
            }
            await analyzer.init();
            this.analyzer = analyzer;
        }
    }
    return {Kuroshiro: {default: Instance}, KuromojiAnalyzer, analyzers};
}

beforeEach(() => {
    delete window.kuroshiro;
    delete window.Kuroshiro;
    document.head.innerHTML = "";
});

describe("TSHRetryLoad", () => {
    it("tries a failed load again, up to its last try", async () => {
        const {TSHRetryLoad} = overlay();
        let tries = 0;
        const load = () => (++tries < ATTEMPTS
            ? Promise.reject(new Event("error")) : Promise.resolve("loaded"));

        await expect(TSHRetryLoad(load)).resolves.toBe("loaded");
        expect(tries).toBe(ATTEMPTS);
    });

    it("rejects with the last failure when every try failed", async () => {
        const {TSHRetryLoad} = overlay();
        let tries = 0;
        const load = () => Promise.reject(new Error(`try ${++tries}`));

        await expect(TSHRetryLoad(load)).rejects.toThrow(`try ${ATTEMPTS}`);
        expect(tries).toBe(ATTEMPTS);
    });

    it("is tried more than once", () => {
        expect(ATTEMPTS).toBeGreaterThan(1);
    });
});

describe("TSHLoadScript", () => {
    const src = "../include/gsap.min.js";

    it("resolves once the script has loaded", async () => {
        const {TSHLoadScript} = overlay();
        const loading = TSHLoadScript(src);
        document.head.querySelector("script").dispatchEvent(new Event("load"));

        await expect(loading).resolves.toBeDefined();
        expect(document.head.querySelectorAll("script")).toHaveLength(1);
    });

    it("rejects with an Error naming the script, not the bare event", async () => {
        const {TSHLoadScript} = overlay();
        const loading = TSHLoadScript(src);
        const element = document.head.querySelector("script");
        expect(element.getAttribute("src")).toBe(src);
        const event = new Event("error");
        element.dispatchEvent(event);

        const error = await loading.catch((reason) => reason);
        expect(error).toBeInstanceOf(Error);
        expect(error.message).toContain(src);
        expect(error.cause).toBe(event);
        // Taken out: the next try adds a fresh element.
        expect(document.head.querySelector("script")).toBeNull();
    });
});

describe("LoadKuroshiro", () => {
    it("reads the dictionary on a later try, with a fresh analyzer", async () => {
        const {Kuroshiro, KuromojiAnalyzer, analyzers} = kuroshiroWith(ATTEMPTS - 1);
        const {LoadKuroshiro} = overlay({Kuroshiro, KuromojiAnalyzer});

        await expect(LoadKuroshiro()).resolves.toBeUndefined();
        expect(analyzers).toHaveLength(ATTEMPTS);
        expect(window.kuroshiro).toBeInstanceOf(Kuroshiro.default);
        expect(window.kuroshiro.analyzer).toBe(analyzers[ATTEMPTS - 1]);
        expect(analyzers[0].options).toEqual({dictPath: "../include/kuromoji"});
    });

    it("leaves the names as they are when the dictionary is not read", async () => {
        const {Kuroshiro, KuromojiAnalyzer, analyzers} = kuroshiroWith(Infinity);
        const {Transcript} = overlay({Kuroshiro, KuromojiAnalyzer});
        window.Kuroshiro = Kuroshiro;
        const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
        try {
            // Resolves: the update that shows the name goes on.
            await expect(Transcript("とうきょう")).resolves.toBe("とうきょう");
            expect(analyzers).toHaveLength(ATTEMPTS);
            expect(warn).toHaveBeenCalledTimes(1);
            expect(warn.mock.calls[0][1]).toBeInstanceOf(ProgressEvent);
            // Given up for this page: the next name does not wait for it again.
            await expect(Transcript("おおさか")).resolves.toBe("おおさか");
            expect(analyzers).toHaveLength(ATTEMPTS);
        } finally {
            warn.mockRestore();
        }
        expect(window.kuroshiro).toBeNull();
    });
});

describe("the dictionary's load", () => {
    function withDictionary(more = {}, read = undefined) {
        const {Kuroshiro, KuromojiAnalyzer, analyzers} = kuroshiroWith(0, read);
        window.Kuroshiro = Kuroshiro;
        return {analyzers, ...overlay({Kuroshiro, KuromojiAnalyzer, ...more})};
    }

    it("waits for the first Japanese text", async () => {
        const {analyzers, Transcript} = withDictionary();

        await expect(Transcript("Aya")).resolves.toBe("Aya");
        await expect(Transcript("")).resolves.toBe("");
        await expect(Transcript(undefined)).resolves.toBeUndefined();
        expect(analyzers).toHaveLength(0);

        await expect(Transcript("とうきょう")).resolves.toBe(
            'とうきょう<span class="tsh_transcript">&nbsp;[とうきょう]</span>');
        expect(analyzers).toHaveLength(1);
    });

    it("is one for the page, whatever asks for it", async () => {
        const {analyzers, Transcript} = withDictionary();

        await Promise.all([Transcript("とうきょう"), Transcript("おおさか")]);
        await Transcript("なごや");
        expect(analyzers).toHaveLength(1);
    });

    it("does not come at all with the reading switched off", async () => {
        const {analyzers, Transcript} = withDictionary(
            {settings: {japanese_transcription: {enabled: false}}});

        await expect(Transcript("とうきょう")).resolves.toBe("とうきょう");
        expect(analyzers).toHaveLength(0);
    });

    it("holds the later updates until the names waiting for it are written", async () => {
        let read;
        const written = [];
        const {Transcript, UpdateWrapper} = withDictionary({
            Update: async ({names}) => {
                for (const name of names) {
                    written.push((await Transcript(name)).split("<")[0]);
                }
            },
        }, new Promise((resolve) => {
            read = resolve;
        }));

        const updates = [["とうきょう", "おおさか"], ["Aya"], ["Bob"]]
            .map((names) => UpdateWrapper({names}));
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(written).toEqual([]);

        read();
        await Promise.all(updates);
        // The last word is the last update's.
        expect(written).toEqual(["とうきょう", "おおさか", "Aya", "Bob"]);

        // Only for that load: the next update runs at once, as before.
        UpdateWrapper({names: ["Cid"]});
        await Promise.resolve();
        await Promise.resolve();
        expect(written).toHaveLength(5);
    });
});

describe("Transcript", () => {
    it("adds the reading when the dictionary was read", async () => {
        const {Transcript} = overlay();
        window.Kuroshiro = {default: {Util: {hasJapanese: () => true}}};
        window.kuroshiro = {convert: () => Promise.resolve("toukyou")};

        await expect(Promise.resolve(Transcript("とうきょう"))).resolves.toBe(
            'とうきょう<span class="tsh_transcript">&nbsp;toukyou</span>');
    });

    it("converts a name once, and again after a failed conversion", async () => {
        const {Transcript} = overlay();
        window.Kuroshiro = {default: {Util: {hasJapanese: () => true}}};
        const convert = jest.fn()
            .mockReturnValueOnce(Promise.reject(new Error("analyzer")))
            .mockReturnValue(Promise.resolve("toukyou"));
        window.kuroshiro = {convert};

        await expect(Transcript("とうきょう")).rejects.toThrow("analyzer");
        await Transcript("とうきょう");
        await Transcript("とうきょう");
        expect(convert).toHaveBeenCalledTimes(2);
    });
});
