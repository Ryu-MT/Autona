import {TextDecoder} from "util";
import {streamPreview} from "./archiveStream";

const original = {fetch: global.fetch, MediaSource: global.MediaSource,
                  TextDecoder: global.TextDecoder};
const {createObjectURL, revokeObjectURL} = URL;
let media, buffer, video, failed, stop;

beforeEach(() => {
    global.TextDecoder = TextDecoder;
    global.MediaSource = class extends EventTarget {
        constructor() {
            super();
            media = this;
            this.readyState = "open";
            this.addSourceBuffer = jest.fn(() => buffer);
        }
    };
    buffer = Object.assign(new EventTarget(), {appendBuffer: jest.fn()});
    URL.createObjectURL = jest.fn(() => "blob:preview");
    URL.revokeObjectURL = jest.fn();
    video = Object.assign(new EventTarget(), {paused: true, currentTime: 0});
    failed = jest.fn();
    global.fetch = jest.fn();
    stop = streamPreview(video, "job", 3600, 90.5, failed);
});

afterEach(() => {
    stop();
    Object.assign(global, original);
    Object.assign(URL, {createObjectURL, revokeObjectURL});
});

const response = (opus) => ({ok: true, arrayBuffer: async () =>
    Uint8Array.from(Buffer.from(opus ? "V_VP8 A_OPUS" : "V_VP8")).buffer});
const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

test.each([false, true])("seeks by the job clock, with audio: %s", async (opus) => {
    global.fetch.mockResolvedValue(response(opus));
    media.dispatchEvent(new Event("sourceopen"));
    await settled();
    expect(media.duration).toBe(3600);
    expect(media.addSourceBuffer).toHaveBeenCalledWith(opus
        ? 'video/webm; codecs="vp8, opus"' : 'video/webm; codecs="vp8"');
    expect(buffer.timestampOffset).toBe(90);
    buffer.dispatchEvent(new Event("updateend"));
    expect(global.fetch).toHaveBeenCalledTimes(1);
    video.paused = false;
    video.currentTime = 93;
    video.dispatchEvent(new Event("timeupdate"));
    await settled();
    expect(buffer.timestampOffset).toBe(96);
    video.currentTime = 3410;
    video.dispatchEvent(new Event("seeking"));
    await settled();
    expect(buffer.timestampOffset).toBe(3408);
    expect(global.fetch.mock.calls.map(([url]) => url.split("?")[1])).toEqual([
        "kind=video&start=90.000", "kind=video&start=96.000", "kind=video&start=3408.000",
    ]);
    expect(failed).not.toHaveBeenCalled();
});

test("drops a superseded seek and releases a pending request on leaving", async () => {
    let finish;
    global.fetch.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
    media.dispatchEvent(new Event("sourceopen"));
    video.currentTime = 251;
    video.dispatchEvent(new Event("seeking"));
    finish(response(true));
    await settled();
    expect(global.fetch.mock.calls[1][0]).toMatch(/start=246.000$/);
    stop();
    expect(global.fetch.mock.calls[1][1].signal.aborted).toBe(true);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:preview");
    finish(response(true));
    await settled();
    expect(buffer.appendBuffer).not.toHaveBeenCalled();
    expect(failed).not.toHaveBeenCalled();
});

test("a worker without a usable encoder falls back to the browser", async () => {
    global.fetch.mockResolvedValue({ok: false});
    media.dispatchEvent(new Event("sourceopen"));
    await settled();
    expect(failed).toHaveBeenCalledTimes(1);
    expect(buffer.appendBuffer).not.toHaveBeenCalled();
});
