import {proposals} from "./archiveNames";

const result = {p1: "MARCOS／まるこす", p2: "ドラ右", s1: 2, s2: 1};
const readings = new Map([["ドラ右", ["doramigi"]]]);
const row = {no: 2, games: 3, seen_names: ["DoraMigi", "Ｍａｒｃｏｓ"]};
const job = {sets: [row], unused_sets: [result]};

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
