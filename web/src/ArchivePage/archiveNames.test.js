import {proposals, readTags} from "./archiveNames";

const result = {p1: "MARCOS／まるこす", p2: "ドラ右", s1: 2, s2: 1};
const readings = new Map([["ドラ右", ["doramigi"]]]);
const row = {no: 2, games: 3, seen_names: ["DoraMigi", "Ｍａｒｃｏｓ"]};
const job = {sets: [row], unused_sets: [result]};

test("does not load a dictionary when the OCR only found one player", async () => {
    const append = jest.spyOn(document.head, "appendChild");
    try {
        const tags = await readTags({...job, sets: [{...row, seen_names: ["Marcos"]}]});
        expect(tags.size).toBe(0);
        expect(append).not.toHaveBeenCalled();
    } finally {
        append.mockRestore();
    }
});

test("the bundled reader receives a root-relative dictionary path and romanizes tags", async () => {
    const init = jest.fn();
    window.KuromojiAnalyzer = class {
        constructor(options) { this.options = options; }
    };
    window.Kuroshiro = {default: class {
        init = init;
        convert(name) { return name === "ドラ右" ? "doramigi" : name; }
    }};
    const append = jest.spyOn(document.head, "appendChild").mockImplementation((script) => {
        const file = new URL(script.src).pathname;
        const contents = require("fs").readFileSync(
            require("path").join(__dirname, "../../..", file));
        const hash = require("crypto").createHash("sha384").update(contents).digest("base64");
        expect(script.integrity.split(" ")).toContain("sha384-" + hash);
        script.onload();
        return script;
    });
    try {
        const tags = await readTags(job);
        expect(init.mock.calls[0][0].options.dictPath).toBe("/layout/include/kuromoji");
        expect(proposals(job, tags).get(2)).toBe(result);
    } finally {
        append.mockRestore();
        delete window.KuromojiAnalyzer;
        delete window.Kuroshiro;
    }
});

test("matches a whole alias in either order, preserving the official result", () => {
    expect(proposals(job, readings).get(2)).toBe(result);
    const ocr = {...job, sets: [{...row, game_spans: [[1, 5]], seen_names: []}],
        games: [[1, 5]], games_ocr: [{names: {"TEAM | マルコス": 1, ドラ右: 0.8, other: 0.1}}]};
    expect(proposals(ocr, new Map()).get(2)).toBe(result);
});

test("rejects substrings, ambiguous rematches, score conflicts and duplicate blocks", () => {
    for (const seen_names of [["DoraMigi", "Marc"], ["MARCOS"], ["MARCOS", "まるこす"]]) {
        expect(proposals({...job, sets: [{...row, seen_names}]}, readings).size).toBe(0);
    }
    expect(proposals({...job, unused_sets: [result, {...result, round: "GF"}]},
                     readings).size).toBe(0);
    expect(proposals({...job, sets: [{...row, games: 2}]}, readings).size).toBe(0);
    expect(proposals({...job, sets: [row, {...row, no: 1}]}, readings).size).toBe(0);
    expect(proposals({...job, sets: [{...row, set: {p1: "A", p2: "B"}}]},
                     readings).size).toBe(0);
});
