/**
 * result_vertical_list: plain white vertical list result, 720 px wide.
 *
 * Header (tournament name + "N entrants - location [Mon. D]") and the ranking
 * list in one column. Each row: "rank. [flag] name [icons]". Every size is
 * fixed: the page grows downwards with the rows, and the picture is as tall
 * as the page (the manifest's fitHeight).
 *
 * Template contract 2 (layout/README.md): drawn by Autona.onRender
 * (../include/autona.js). An exception here is the render's error.
 * payload = { data, config, layout }; config and layout are not used.
 *   data.players = [{ rank, name, sponsor, characters, character, country }]
 *   data.tournamentName, data.numEntrants, data.location, data.startAt
 */

const PAGE_W = 720;
const SIDE_MARGIN = 40; // the padding of .result (result.css)
const MIN_SCALE_X = 0.4;
// The row, whatever the number of rows.
const ROW_H = 76;
const FONT_PX = 30;
const ICON_PX = 60;
const FLAG_H = 27;
const ROW_GAP = 12;
const ICON_GAP = 5;
// The square cut around a character's eyes (characterPicture/attachCropped).
const CROP_RATIO_FULL = 0.4;
const CROP_RATIO_OTHER = 0.75;
const EYE_Y = 0.42;

let _fontsInjected = false;

async function drawVerticalList(payload) {
  const data = (payload && payload.data) || {};

  injectFonts();
  const root = document.getElementById("result");
  root.textContent = "";

  const maxW = PAGE_W - SIDE_MARGIN * 2;
  const rows = sortedRows(data.players);

  // Header
  const header = document.createElement("div");
  header.className = "header";
  const titleText = String(data.tournamentName || "");
  const subtitleText = subtitle(data);
  let title = null;
  let sub = null;
  if (titleText) {
    title = document.createElement("div");
    title.className = "title";
    title.textContent = titleText;
    header.appendChild(title);
  }
  if (subtitleText) {
    sub = document.createElement("div");
    sub.className = "subtitle";
    sub.textContent = subtitleText;
    header.appendChild(sub);
  }
  if (title || sub) root.appendChild(header);

  const rowH = ROW_H;
  const fontPx = FONT_PX;
  const iconPx = ICON_PX;
  const flagH = FLAG_H;
  const gap = ROW_GAP;
  const iconGap = ICON_GAP;

  const list = document.createElement("div");
  list.className = "list";
  const maxRank = rows.reduce((m, r) => Math.max(m, r.rank), 0);
  const rankWidthEm = String(maxRank).length >= 2 ? 2.0 : 1.3;
  // Once any row has a flag, a row without one keeps an empty slot of the
  // same width so that the names stay aligned.
  const anyFlag = rows.some((r) => r.flag);
  const loads = [];

  rows.forEach((r) => {
    const row = document.createElement("div");
    row.className = "row";
    row.style.height = rowH + "px";
    row.style.fontSize = fontPx + "px";
    row.style.gap = gap + "px";

    const rank = document.createElement("span");
    rank.className = "rank";
    rank.style.width = rankWidthEm + "em";
    rank.textContent = r.rank + ".";
    row.appendChild(rank);

    if (r.flag) {
      const flag = document.createElement("img");
      flag.className = "flag";
      flag.style.height = flagH + "px";
      flag.style.width = Math.round(flagH * 1.5) + "px";
      flag.style.borderRadius = Math.max(2, Math.round(flagH * 0.15)) + "px";
      flag.style.borderWidth = (flagH >= 24 ? 2 : 1) + "px";
      loads.push(attachImage(flag, r.flag));
      row.appendChild(flag);
    } else if (anyFlag) {
      const slot = document.createElement("span");
      slot.className = "flag-slot";
      slot.style.height = flagH + "px";
      slot.style.width = Math.round(flagH * 1.5) + "px";
      row.appendChild(slot);
    }

    const name = document.createElement("span");
    name.className = "name";
    name.textContent = r.label;
    row.appendChild(name);

    if (r.icons.length > 0) {
      const icons = document.createElement("div");
      icons.className = "icons";
      icons.style.gap = iconGap + "px";
      r.icons.forEach((pick) => {
        const box = document.createElement("div");
        box.className = "icon";
        box.style.width = iconPx + "px";
        box.style.height = iconPx + "px";
        // Corner and frame follow the size (a fixed one rounds a small box).
        box.style.borderRadius = Math.max(3, Math.round(iconPx * 0.14)) + "px";
        const frame = iconPx >= 48 ? 2 : 1;
        box.style.borderWidth = frame + "px";
        const img = document.createElement("img");
        box.appendChild(img);
        // The box is border-box: the picture fills the inside of the frame.
        loads.push(pick.eye
          ? attachCropped(img, pick, iconPx - frame * 2)
          : attachImage(img, pick.src).then(() => img.classList.add("whole")));
        icons.appendChild(box);
      });
      row.appendChild(icons);
    }
    list.appendChild(row);
  });
  if (rows.length > 0) root.appendChild(list);

  await Promise.allSettled(loads);
  await document.fonts.ready;
  await new Promise((resolve) => setTimeout(resolve, 50));

  fitCentered(title, maxW);
  fitCentered(sub, maxW);
  list.querySelectorAll(".row").forEach((row) => fitName(row, maxW));
}

Autona.onRender(drawVerticalList);

function injectFonts() {
  if (_fontsInjected) return;
  _fontsInjected = true;

  // Noto Sans JP, shipped (not every Windows has it): one variable font for
  // every weight, so the picture is the same on any PC.
  const style = document.createElement("style");
  const path = "../../assets/font/NotoSansJP/NotoSansJP-VF.woff2";
  style.textContent = `
    @font-face {
      font-family: "Noto Sans JP";
      src: url("${path}") format("woff2");
      font-weight: 100 900;
      font-display: block;
    }
  `;
  document.head.appendChild(style);
}

// Rows with a name, in rank order (ties keep their original order).
function sortedRows(players) {
  const list = Array.isArray(players) ? players : [];
  const out = [];
  list.forEach((p, i) => {
    if (!p || typeof p !== "object") return;
    const name = String(p.name == null ? "" : p.name).trim();
    if (!name) return;
    const sponsor = String(p.sponsor == null ? "" : p.sponsor).trim();
    let rank = Number(p.rank);
    if (!(rank > 0)) rank = i + 1;
    const flag = p.country && typeof p.country === "object" && p.country.asset
      ? resolveAssetPath(p.country.asset) : "";
    out.push({
      index: i,
      rank: rank,
      label: sponsor ? sponsor + " | " + name : name,
      flag: flag,
      icons: characterIcons(p),
    });
  });
  out.sort((a, b) => (a.rank - b.rank) || (a.index - b.index));
  return out;
}

function characterIcons(p) {
  let chars = Array.isArray(p.characters) ? p.characters : [];
  if (chars.length === 0 && p.character && typeof p.character === "object"
      && Object.keys(p.character).length > 0) {
    chars = [p.character];
  }
  const out = [];
  chars.slice(0, 3).forEach((c) => {
    const pick = characterPicture(c);
    if (pick) out.push(pick);
  });
  return out;
}

// The picture of a character: a square cut around its eyes from a picture
// that has them (full, else portrait, else any other), else the whole small
// picture (a kind whose type has "icon", else portrait, else full).
// Returns { src, eye: {x, y} | null, size: {x, y} | null, ratio } or null.
function characterPicture(char) {
  const assets = char && char.assets;
  if (!assets || typeof assets !== "object") return null;
  const entries = Object.keys(assets).map((key) => {
    const v = assets[key];
    const path = typeof v === "string" ? v : (v && v.asset);
    let types = v && typeof v === "object" ? v.type : [];
    types = Array.isArray(types) ? types : [types];
    return {
      key: key,
      path: path,
      types: types.map((t) => String(t)),
      eye: v && typeof v === "object" ? validPoint(v.eyesight) : null,
      size: v && typeof v === "object" ? validPoint(v.image_size) : null,
    };
  }).filter((e) => typeof e.path === "string" && e.path);
  const has = (e, word) => e.types.some((t) => t.indexOf(word) >= 0)
    || e.key.indexOf(word) >= 0;

  const withEye = entries.filter((e) => e.eye && !has(e, "icon"));
  const cut = withEye.find((e) => has(e, "full"))
    || withEye.find((e) => has(e, "portrait"))
    || withEye[0];
  if (cut) {
    return {
      src: resolveAssetPath(cut.path),
      eye: cut.eye,
      size: cut.size,
      // How much of the picture's shorter side the square takes: a full body
      // picture needs a tight cut to show the face, a portrait a loose one.
      ratio: has(cut, "full") ? CROP_RATIO_FULL : CROP_RATIO_OTHER,
    };
  }
  const hit = entries.find((e) => has(e, "icon"))
    || entries.find((e) => has(e, "portrait"))
    || entries.find((e) => has(e, "full"));
  return hit
    ? { src: resolveAssetPath(hit.path), eye: null, size: null, ratio: 1 }
    : null;
}

function validPoint(p) {
  if (!p || typeof p !== "object") return null;
  const x = Number(p.x);
  const y = Number(p.y);
  return isFinite(x) && isFinite(y) ? { x: x, y: y } : null;
}

// Loads the picture into img and places it so that the square box (side
// boxPx) shows a square cut around the eyes: the eyes centered across and at
// EYE_Y of the height, the cut kept inside the picture.
function attachCropped(img, pick, boxPx) {
  return attachImage(img, pick.src).then(() => {
    const w = (pick.size && pick.size.x) || img.naturalWidth;
    const h = (pick.size && pick.size.y) || img.naturalHeight;
    if (!(w > 0 && h > 0)) return;
    const side = Math.min(w, h) * pick.ratio;
    const left = clamp(pick.eye.x - side / 2, 0, w - side);
    const top = clamp(pick.eye.y - side * EYE_Y, 0, h - side);
    const scale = boxPx / side;
    img.style.width = w * scale + "px";
    img.style.height = h * scale + "px";
    img.style.left = -left * scale + "px";
    img.style.top = -top * scale + "px";
  });
}

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), Math.max(lo, hi));
}

function resolveAssetPath(path) {
  if (typeof path !== "string" || !path) return "";
  if (path.startsWith("./") || path.startsWith("assets/")
      || path.startsWith("user_data/") || path.startsWith("layout/")) {
    return "../../" + path;
  }
  if (/^[A-Z]:/i.test(path)) {
    return "file:///" + path.replace(/\\/g, "/");
  }
  return path;
}

// Sets src and resolves once loaded; a picture that fails is removed.
function attachImage(img, src) {
  return new Promise((resolve) => {
    img.onload = () => resolve();
    img.onerror = () => {
      img.style.visibility = "hidden";
      resolve();
    };
    img.src = src;
  });
}

function subtitle(data) {
  const main = [];
  const n = Number(data.numEntrants);
  if (n > 0) main.push(n + " entrants");
  const loc = typeof data.location === "string" ? data.location.trim() : "";
  if (loc) main.push(loc);
  const out = [];
  if (main.length > 0) out.push(main.join(" - "));
  // The raw day (YYYY-MM-DD) when there is one: startAt is the PC's short
  // date, which Date reads only in some locales.
  const date = formatDay(data.startAtDate) || formatDate(data.startAt);
  if (date) out.push("[" + date + "]");
  return out.join(" ");
}

// "Mon. D" for what Date can read, the original text otherwise, "" for none.
function formatDate(value) {
  if (value == null || value === "") return "";
  const s = String(value).trim();
  if (!s) return "";
  let d = null;
  if (/^\d+$/.test(s)) {
    const num = Number(s);
    d = new Date(num > 1e12 ? num : num * 1000);
  } else {
    const direct = new Date(s);
    if (!isNaN(direct.getTime())) {
      d = direct;
    } else {
      const m = s.match(/^(\d{1,4})[\/\-.](\d{1,2})[\/\-.](\d{1,4})$/);
      if (m) {
        const a = parseInt(m[1], 10);
        const b = parseInt(m[2], 10);
        const c = parseInt(m[3], 10);
        if (a > 31) d = new Date(a, b - 1, c);
        else if (c > 31) d = a > 12 ? new Date(c, b - 1, a) : new Date(c, a - 1, b);
      }
    }
  }
  if (!d || isNaN(d.getTime())) return s;
  return monthDay(d.getMonth(), d.getDate());
}

// "Mon. D" for a raw day "YYYY-MM-DD" (read as is: no time zone), else "".
function formatDay(value) {
  const m = typeof value === "string"
    ? value.trim().match(/^(\d{4})-(\d{2})-(\d{2})$/) : null;
  if (!m) return "";
  const month = parseInt(m[2], 10);
  const day = parseInt(m[3], 10);
  if (!(month >= 1 && month <= 12 && day >= 1 && day <= 31)) return "";
  return monthDay(month - 1, day);
}

function monthDay(monthIndex, day) {
  const months = ["Jan.", "Feb.", "Mar.", "Apr.", "May", "Jun.",
                  "Jul.", "Aug.", "Sep.", "Oct.", "Nov.", "Dec."];
  return months[monthIndex] + " " + day;
}

// Compress a centered text sideways when it is wider than maxW.
function fitCentered(el, maxW) {
  if (!el) return;
  el.style.transform = "";
  const w = el.scrollWidth;
  if (w > maxW && w > 0) {
    el.style.transformOrigin = "center";
    el.style.transform = "scaleX(" + Math.max(MIN_SCALE_X, maxW / w) + ")";
  }
}

// Compress only the name so the row fits maxW; icons keep their size. The
// freed width is given back with a negative margin (transform keeps layout).
function fitName(row, maxW) {
  const name = row.querySelector(".name");
  if (!name) return;
  name.style.transform = "";
  name.style.marginRight = "";
  const rowW = row.scrollWidth;
  const nameW = name.getBoundingClientRect().width;
  if (rowW > maxW && nameW > 0) {
    const target = Math.max(nameW * MIN_SCALE_X, nameW - (rowW - maxW));
    name.style.transform = "scaleX(" + (target / nameW) + ")";
    name.style.marginRight = -(nameW - target) + "px";
  }
}
