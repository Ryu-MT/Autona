import {pcmOut, quietOut, tailLimit} from "./archiveAudio";

test("limits the tail to eight seconds, video length and the next reviewed IN", () => {
    const row = {no: 1, start: 5, end: 50};
    const next = {no: 2, start: 51.237, end: 100};
    expect(tailLimit(row, {sets: [row]})).toBe(58);
    expect(tailLimit(row, {sets: [row], duration: 53.256})).toBe(53.25);
    expect(tailLimit(row, {sets: [next, row]})).toBe(50.98);
    expect(tailLimit(row, {sets: [row, {...next, start: 49}]})).toBeLessThan(50);
});

const track = (level) => Array.from({length: 60}, (_, i) => ({
    time: 9 + i / 20, rms: level(i),
}));

test("finds the first sustained drop, ignoring a brief dip and earlier silence", () => {
    const samples = track((i) => i < 10 || i === 21 || i >= 35 ? 0.01 : 0.2);
    expect(quietOut(samples, 10)).toBe(11.05);
    expect(quietOut(samples.filter(({time}) => time < 11 || time > 11.6), 10)).toBeNull();
});

test("no suggestion from absent, silent, constant or mildly varying audio", () => {
    expect(quietOut([], 10)).toBeNull();
    expect(quietOut(track(() => 0), 10)).toBeNull();
    expect(quietOut(track(() => 0.1), 10)).toBeNull();
    expect(quietOut(track((i) => i % 2 ? 0.1 : 0.2), 10)).toBeNull();
});

test("the worker's samples use the original OUT clock and stop before the next set", () => {
    const data = new Float32Array(16000 * 3);
    data.fill(0.2, 0, 16000 * 1.75);
    expect(pcmOut(data, 5400, 5402)).toBe(5401.05);
    expect(pcmOut(data, 5400, 5401)).toBeNull();
});
