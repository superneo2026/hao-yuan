"use strict";

const ANSI_RE = /\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]/g;

function detectTruecolor() {
  const forced = String(process.env.HAOYUAN_COLOR || "").trim().toLowerCase();
  if (forced === "truecolor" || forced === "24bit" || forced === "true") return true;
  if (forced === "256" || forced === "256color" || forced === "off") return false;
  const colorterm = String(process.env.COLORTERM || "").toLowerCase();
  if (colorterm.includes("truecolor") || colorterm.includes("24bit")) return true;
  const term = String(process.env.TERM || "").toLowerCase();
  return term.includes("kitty") || term.includes("alacritty") || term.includes("wezterm") || term.includes("ghostty");
}

const TRUECOLOR = detectTruecolor();

const PALETTE_256 = {
  text: 252,
  bright: 255,
  muted: 245,
  faint: 240,
  accent: 75,
  accent2: 141,
  accent3: 213,
  green: 78,
  red: 203,
  yellow: 220,
  orange: 215,
  cyan: 80,
  purple: 141,
  pink: 213,
  code: 180,
  userBg: 236,
  panelBg: 235,
  inputBg: 234,
  selectedBg: 238,
  codeBg: 235,
  headerBg: 235,
  footerBg: 234,
  border: 240,
  borderFocus: 75,
  borderWarn: 215,
  borderDanger: 203,
  cursorBg: 75,
  cursorFg: 232,
  badgeBg: 238,
  toastBg: 238,
};

const PALETTE_TRUE = {
  text: "#d5dbe7",
  bright: "#f7f9fd",
  muted: "#8b95aa",
  faint: "#5c657a",
  accent: "#6fa8ff",
  accent2: "#b391ff",
  accent3: "#f58bd3",
  green: "#5fd89c",
  red: "#ff6f83",
  yellow: "#ffd166",
  orange: "#ffa45c",
  cyan: "#5cd4ea",
  purple: "#b993ff",
  pink: "#ff92c2",
  code: "#e8c47f",
  userBg: "#252b38",
  panelBg: "#161a23",
  inputBg: "#1b202b",
  selectedBg: "#303a50",
  codeBg: "#11151e",
  headerBg: "#141923",
  footerBg: "#121620",
  border: "#3b455c",
  borderFocus: "#6fa8ff",
  borderWarn: "#ffb454",
  borderDanger: "#ff6f83",
  cursorBg: "#6fa8ff",
  cursorFg: "#0b0e14",
  badgeBg: "#2a3142",
  toastBg: "#2d3547",
};

const P = TRUECOLOR ? { ...PALETTE_TRUE } : { ...PALETTE_256 };

function parseColor(value) {
  if (value == null) return null;
  if (typeof value === "number") return `5;${value}`;
  const text = String(value).trim();
  if (!text) return null;
  if (text.startsWith("#")) {
    let hex = text.slice(1);
    if (hex.length === 3) hex = hex.split("").map((ch) => ch + ch).join("");
    if (hex.length === 6 && /^[0-9a-fA-F]{6}$/.test(hex)) {
      const r = Number.parseInt(hex.slice(0, 2), 16);
      const g = Number.parseInt(hex.slice(2, 4), 16);
      const b = Number.parseInt(hex.slice(4, 6), 16);
      return `2;${r};${g};${b}`;
    }
    return null;
  }
  if (/^\d+$/.test(text)) return `5;${text}`;
  return text;
}

function fgOpen(color) {
  const parsed = parseColor(color);
  return parsed == null ? "" : `\x1b[38;${parsed}m`;
}

function bgOpen(color) {
  const parsed = parseColor(color);
  return parsed == null ? "" : `\x1b[48;${parsed}m`;
}

function ansi(style, text) {
  const value = String(text == null ? "" : text);
  if (!style) return value;
  const codes = [];
  if (style.bold) codes.push(1);
  if (style.dim) codes.push(2);
  if (style.italic) codes.push(3);
  if (style.underline) codes.push(4);
  if (style.inverse) codes.push(7);
  if (style.strike) codes.push(9);
  if (style.fg != null) {
    const parsed = parseColor(style.fg);
    if (parsed != null) codes.push(`38;${parsed}`);
  }
  if (style.bg != null) {
    const parsed = parseColor(style.bg);
    if (parsed != null) codes.push(`48;${parsed}`);
  }
  if (!codes.length) return value;
  return `\x1b[${codes.join(";")}m${value}\x1b[0m`;
}

function toRgb(color) {
  if (typeof color === "string" && color.startsWith("#")) {
    let hex = color.slice(1);
    if (hex.length === 3) hex = hex.split("").map((ch) => ch + ch).join("");
    if (hex.length === 6 && /^[0-9a-fA-F]{6}$/.test(hex)) {
      return [
        Number.parseInt(hex.slice(0, 2), 16),
        Number.parseInt(hex.slice(2, 4), 16),
        Number.parseInt(hex.slice(4, 6), 16),
      ];
    }
  }
  return null;
}

function rgbHex(r, g, b) {
  const clamp = (value) => Math.max(0, Math.min(255, Math.round(value)));
  return `#${[clamp(r), clamp(g), clamp(b)].map((value) => value.toString(16).padStart(2, "0")).join("")}`;
}

function gradientText(text, fromColor, toColor, style = {}) {
  const chars = [...String(text == null ? "" : text)];
  const from = toRgb(fromColor);
  const to = toRgb(toColor);
  if (!chars.length) return "";
  if (!from || !to) {
    return ansi({ ...style, fg: fromColor || toColor }, text);
  }
  const denominator = Math.max(1, chars.length - 1);
  let output = "";
  chars.forEach((ch, index) => {
    const ratio = index / denominator;
    const color = rgbHex(
      from[0] + (to[0] - from[0]) * ratio,
      from[1] + (to[1] - from[1]) * ratio,
      from[2] + (to[2] - from[2]) * ratio
    );
    output += ansi({ ...style, fg: color }, ch);
  });
  return output;
}

function stripAnsi(value) {
  return String(value == null ? "" : value).replace(ANSI_RE, "");
}

function isCombining(cp) {
  return (
    (cp >= 0x0300 && cp <= 0x036f) ||
    (cp >= 0x0483 && cp <= 0x0489) ||
    (cp >= 0x0591 && cp <= 0x05bd) ||
    (cp >= 0x0610 && cp <= 0x061a) ||
    (cp >= 0x064b && cp <= 0x065f) ||
    (cp >= 0x1ab0 && cp <= 0x1aff) ||
    (cp >= 0x1dc0 && cp <= 0x1dff) ||
    (cp >= 0x20d0 && cp <= 0x20ff) ||
    (cp >= 0xfe00 && cp <= 0xfe0f) ||
    (cp >= 0xfe20 && cp <= 0xfe2f) ||
    (cp >= 0x200b && cp <= 0x200f)
  );
}

function charWidth(cp) {
  if (cp === 0) return 0;
  if (cp < 32 || (cp >= 0x7f && cp < 0xa0)) return 0;
  if (isCombining(cp)) return 0;
  if (
    (cp >= 0x1100 && cp <= 0x115f) ||
    cp === 0x2329 ||
    cp === 0x232a ||
    (cp >= 0x2e80 && cp <= 0xa4cf && cp !== 0x303f) ||
    (cp >= 0xac00 && cp <= 0xd7a3) ||
    (cp >= 0xf900 && cp <= 0xfaff) ||
    (cp >= 0xfe10 && cp <= 0xfe19) ||
    (cp >= 0xfe30 && cp <= 0xfe6f) ||
    (cp >= 0xff00 && cp <= 0xff60) ||
    (cp >= 0xffe0 && cp <= 0xffe6) ||
    (cp >= 0x1f300 && cp <= 0x1faff) ||
    (cp >= 0x20000 && cp <= 0x3fffd)
  ) {
    return 2;
  }
  return 1;
}

function wcwidth(value) {
  let width = 0;
  for (const ch of String(value == null ? "" : value)) {
    width += charWidth(ch.codePointAt(0));
  }
  return width;
}

function truncateAnsi(value, width, ellipsis = "") {
  const text = String(value == null ? "" : value);
  if (width <= 0) return "";
  const target = Math.max(0, width - wcwidth(ellipsis));
  let out = "";
  let visible = 0;
  let index = 0;
  let sawAnsi = false;
  let truncated = false;
  while (index < text.length) {
    if (text[index] === "\x1b") {
      ANSI_RE.lastIndex = index;
      const match = ANSI_RE.exec(text);
      if (match && match.index === index) {
        out += match[0];
        sawAnsi = true;
        index += match[0].length;
        continue;
      }
    }
    const cp = text.codePointAt(index);
    const ch = String.fromCodePoint(cp);
    const cw = charWidth(cp);
    if (visible + cw > target) {
      truncated = true;
      break;
    }
    out += ch;
    visible += cw;
    index += ch.length;
  }
  if (ellipsis && (truncated || index < text.length)) out += ansi({ fg: P.muted }, ellipsis);
  if (sawAnsi && !out.endsWith("\x1b[0m")) out += "\x1b[0m";
  return out;
}

function padAnsi(value, width, align = "left") {
  const text = String(value == null ? "" : value);
  const visible = wcwidth(stripAnsi(text));
  if (visible > width) {
    const clipped = truncateAnsi(text, width, width > 2 ? "…" : "");
    const clippedWidth = wcwidth(stripAnsi(clipped));
    return clipped + (align === "right" ? "" : " ".repeat(Math.max(0, width - clippedWidth)));
  }
  const gap = " ".repeat(Math.max(0, width - visible));
  return align === "right" ? `${gap}${text}` : `${text}${gap}`;
}

function applyBg(raw, bg, width) {
  const text = String(raw == null ? "" : raw);
  if (bg == null) {
    const clipped = truncateAnsi(text, width);
    const visible = wcwidth(stripAnsi(clipped));
    return clipped + " ".repeat(Math.max(0, width - visible));
  }
  const open = bgOpen(bg);
  if (!open) {
    const clipped = truncateAnsi(text, width);
    const visible = wcwidth(stripAnsi(clipped));
    return clipped + " ".repeat(Math.max(0, width - visible));
  }
  let body = truncateAnsi(text, width).replace(/\x1b\[0m/g, `\x1b[0m${open}`);
  const visible = wcwidth(stripAnsi(body));
  if (visible < width) body += " ".repeat(Math.max(0, width - visible));
  return `${open}${body}\x1b[0m`;
}

function styleKey(style) {
  if (!style) return "";
  return [
    style.bold ? 1 : 0,
    style.dim ? 1 : 0,
    style.italic ? 1 : 0,
    style.underline ? 1 : 0,
    style.inverse ? 1 : 0,
    style.strike ? 1 : 0,
    style.fg == null ? "" : style.fg,
    style.bg == null ? "" : style.bg,
  ].join(":");
}

function renderSegments(segments) {
  let output = "";
  for (const seg of segments) output += ansi(seg.style, seg.text);
  return output;
}

function wrapTokens(tokens, width, options = {}) {
  const prefixFirst = options.prefixFirst || "";
  const prefixRest = options.prefixRest != null ? options.prefixRest : "";
  const keepLeadingSpaces = options.keepLeadingSpaces === true;
  const firstWidth = wcwidth(stripAnsi(prefixFirst));
  const restWidth = wcwidth(stripAnsi(prefixRest));
  const availFirst = Math.max(1, width - firstWidth);
  const availRest = Math.max(1, width - restWidth);

  const atoms = [];
  for (const token of tokens) {
    const text = String(token.text == null ? "" : token.text);
    if (!text) continue;
    let word = "";
    const flush = () => {
      if (!word) return;
      atoms.push({ text: word, width: wcwidth(word), style: token.style, space: false });
      word = "";
    };
    for (const ch of text) {
      const cp = ch.codePointAt(0);
      const cw = charWidth(cp);
      if (ch === " " || ch === "\t") {
        flush();
        atoms.push({ text: " ", width: 1, style: token.style, space: true });
      } else if (cw === 2) {
        flush();
        atoms.push({ text: ch, width: cw, style: token.style, space: false });
      } else {
        word += ch;
      }
    }
    flush();
  }

  const lines = [];
  let current = [];
  let currentWidth = 0;
  let maxWidth = availFirst;

  const addSegment = (text, style) => {
    const key = styleKey(style);
    const last = current[current.length - 1];
    if (last && styleKey(last.style) === key) last.text += text;
    else current.push({ text, style: style || {} });
  };

  const commit = () => {
    const prefix = lines.length === 0 ? prefixFirst : prefixRest;
    let line = prefix + renderSegments(current);
    line = line.replace(/[ \t]+$/, "");
    lines.push(line);
    current = [];
    currentWidth = 0;
    maxWidth = availRest;
  };

  for (const atom of atoms) {
    if (atom.space) {
      if (!current.length) {
        if (!keepLeadingSpaces) continue;
        if (currentWidth + atom.width > maxWidth) continue;
        addSegment(" ", atom.style);
        currentWidth += atom.width;
        continue;
      }
      if (currentWidth + atom.width > maxWidth) {
        commit();
        continue;
      }
      addSegment(" ", atom.style);
      currentWidth += atom.width;
      continue;
    }
    if (atom.width > maxWidth) {
      for (const ch of atom.text) {
        const cw = charWidth(ch.codePointAt(0));
        if (currentWidth + cw > maxWidth && current.length) commit();
        addSegment(ch, atom.style);
        currentWidth += cw;
      }
      continue;
    }
    if (currentWidth + atom.width > maxWidth && current.length) {
      commit();
    }
    addSegment(atom.text, atom.style);
    currentWidth += atom.width;
  }
  if (current.length || !lines.length) commit();
  return lines;
}

function wrapPlain(text, width, style = {}) {
  const lines = [];
  const parts = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
  for (const part of parts) {
    if (!part) {
      lines.push("");
      continue;
    }
    lines.push(...wrapTokens([{ text: part, style }], width));
  }
  return lines;
}

function findClosingMarker(source, marker, from) {
  let at = source.indexOf(marker, from);
  while (at !== -1) {
    if (at > 0 && source[at - 1] === "\\") {
      at = source.indexOf(marker, at + marker.length);
      continue;
    }
    return at;
  }
  return -1;
}

function parseInline(text, baseStyle = {}) {
  const source = String(text == null ? "" : text);
  const out = [];
  let index = 0;
  let buffer = "";
  const flush = () => {
    if (!buffer) return;
    out.push({ text: buffer, style: baseStyle });
    buffer = "";
  };
  const pushText = (value, extra) => {
    flush();
    if (value) out.push({ text: value, style: { ...baseStyle, ...extra } });
  };

  while (index < source.length) {
    const ch = source[index];
    if (ch === "`") {
      let run = 1;
      while (source[index + run] === "`") run += 1;
      const marker = "`".repeat(run);
      const end = source.indexOf(marker, index + run);
      if (end >= index + run) {
        let code = source.slice(index + run, end);
        if (code.length > 1 && code.startsWith(" ") && code.endsWith(" ") && code.trim()) {
          code = code.slice(1, -1);
        }
        pushText(code || " ", { fg: P.code, bg: P.codeBg });
        index = end + run;
        continue;
      }
    }
    if (source.startsWith("***", index) || source.startsWith("___", index)) {
      const marker = source.slice(index, index + 3);
      const end = findClosingMarker(source, marker, index + 3);
      if (end > index + 3) {
        flush();
        out.push(...parseInline(source.slice(index + 3, end), { ...baseStyle, bold: true, italic: true }));
        index = end + 3;
        continue;
      }
    }
    if (source.startsWith("**", index) || source.startsWith("__", index)) {
      const marker = source.slice(index, index + 2);
      const end = findClosingMarker(source, marker, index + 2);
      if (end > index + 2 && source.slice(index + 2, end).trim()) {
        flush();
        out.push(...parseInline(source.slice(index + 2, end), { ...baseStyle, bold: true }));
        index = end + 2;
        continue;
      }
    }
    if (source.startsWith("~~", index)) {
      const end = findClosingMarker(source, "~~", index + 2);
      if (end > index + 2) {
        flush();
        out.push(...parseInline(source.slice(index + 2, end), { ...baseStyle, strike: true }));
        index = end + 2;
        continue;
      }
    }
    if ((ch === "*" || ch === "_") && source[index + 1] && !/\s/.test(source[index + 1])) {
      const intraword = ch === "_" && index > 0 && /[A-Za-z0-9]/.test(source[index - 1]);
      if (!intraword) {
        let end = -1;
        let from = index + 1;
        while (from < source.length) {
          const at = source.indexOf(ch, from);
          if (at === -1) break;
          const leftOk = !/\s/.test(source[at - 1] || "");
          const rightOk = ch !== "_" || at + 1 >= source.length || !/[A-Za-z0-9]/.test(source[at + 1]);
          if (leftOk && rightOk) {
            end = at;
            break;
          }
          from = at + 1;
        }
        if (end > index + 1) {
          flush();
          out.push(...parseInline(source.slice(index + 1, end), { ...baseStyle, italic: true }));
          index = end + 1;
          continue;
        }
      }
    }
    if (ch === "!" && source[index + 1] === "[") {
      const match = /^!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)/.exec(source.slice(index));
      if (match) {
        flush();
        out.push({ text: "▧ ", style: { ...baseStyle, fg: P.accent2 } });
        pushText(match[1] || "image", { fg: P.accent, underline: true });
        if (match[2] && match[2] !== match[1]) pushText(` (${match[2]})`, { fg: P.muted });
        index += match[0].length;
        continue;
      }
    }
    if (ch === "[") {
      const match = /^\[([^\]]+)\]\(\s*([^)\s]+)(?:\s+"[^"]*")?\s*\)/.exec(source.slice(index));
      if (match) {
        pushText(match[1], { fg: P.accent, underline: true });
        if (match[2] && match[2] !== match[1]) {
          pushText(` (${match[2]})`, { fg: P.muted });
        }
        index += match[0].length;
        continue;
      }
    }
    if (ch === "<") {
      const auto = /^<((?:https?:\/\/|mailto:)[^>\s]+)>/.exec(source.slice(index));
      if (auto) {
        pushText(auto[1], { fg: P.accent, underline: true });
        index += auto[0].length;
        continue;
      }
    }
    if (ch === "h" && (source.startsWith("http://", index) || source.startsWith("https://", index))) {
      const prev = index > 0 ? source[index - 1] : "";
      if (!prev || !/[A-Za-z0-9_/]/.test(prev)) {
        const match = /^https?:\/\/[^\s<>"'`]+/.exec(source.slice(index));
        if (match) {
          let url = match[0];
          const trailing = /[.,;:!?)\]}]+$/.exec(url);
          if (trailing) url = url.slice(0, -trailing[0].length);
          if (url.length > 8) {
            pushText(url, { fg: P.accent, underline: true });
            index += url.length;
            continue;
          }
        }
      }
    }
    if (ch === "\\" && index + 1 < source.length && /[\\`*_{}\[\]()#+\-.!~|>]/.test(source[index + 1])) {
      buffer += source[index + 1];
      index += 2;
      continue;
    }
    buffer += ch;
    index += 1;
  }
  flush();
  return out;
}

function inlinePlain(text) {
  return parseInline(text)
    .map((token) => token.text)
    .join("");
}

const CODE_KEYWORDS = new Set(
  (
    "function const let var return if else for while do switch case break continue default try catch finally " +
    "throw new class extends super import from export as async await yield of in instanceof typeof void delete " +
    "def lambda pass raise with elif None True False and or not is global nonlocal assert del " +
    "package interface struct type go defer chan select map range func fn impl trait enum match pub mut use crate mod " +
    "public private protected static final abstract synchronized volatile transient native " +
    "int float double long short byte char boolean bool string str number any unknown never object array list dict set tuple " +
    "self this null nil true false SELECT FROM WHERE INSERT UPDATE DELETE CREATE TABLE JOIN LEFT RIGHT INNER OUTER ON GROUP BY ORDER LIMIT OFFSET AS AND OR NOT NULL" +
    ""
  ).split(/\s+/).filter(Boolean)
);

function codeCommentMarkers(lang) {
  const name = String(lang || "").toLowerCase().split(/[\s{[(]/)[0];
  if (["py", "python", "sh", "bash", "zsh", "shell", "yaml", "yml", "ruby", "rb", "perl", "pl", "r", "toml", "ini", "conf", "dockerfile"].includes(name)) {
    return { hash: true, slash: false, html: false };
  }
  if (["html", "htm", "xml", "vue", "svelte"].includes(name)) return { hash: false, slash: false, html: true };
  return { hash: false, slash: true, html: false };
}

function highlightCodeLine(line, lang, palette = P) {
  const source = String(line == null ? "" : line);
  const markers = codeCommentMarkers(lang);
  const defaultStyle = { fg: palette.text };
  const tokens = [];
  const push = (text, style) => {
    if (!text) return;
    const last = tokens[tokens.length - 1];
    if (last && styleKey(last.style) === styleKey(style)) last.text += text;
    else tokens.push({ text, style });
  };
  let index = 0;
  while (index < source.length) {
    const rest = source.slice(index);
    if (markers.hash && rest.startsWith("#")) {
      push(rest, { fg: palette.faint, italic: true });
      break;
    }
    if (markers.slash && rest.startsWith("//")) {
      push(rest, { fg: palette.faint, italic: true });
      break;
    }
    if (markers.html && rest.startsWith("<!--")) {
      const end = rest.indexOf("-->");
      if (end >= 0) {
        push(rest.slice(0, end + 3), { fg: palette.faint, italic: true });
        index += end + 3;
        continue;
      }
      push(rest, { fg: palette.faint, italic: true });
      break;
    }
    if (markers.slash && rest.startsWith("/*")) {
      const end = rest.indexOf("*/");
      if (end >= 0) {
        push(rest.slice(0, end + 2), { fg: palette.faint, italic: true });
        index += end + 2;
        continue;
      }
      push(rest, { fg: palette.faint, italic: true });
      break;
    }
    const ch = source[index];
    if (ch === '"' || ch === "'" || ch === "`") {
      let end = index + 1;
      let escaped = false;
      while (end < source.length) {
        const c = source[end];
        if (escaped) {
          escaped = false;
          end += 1;
          continue;
        }
        if (c === "\\") {
          escaped = true;
          end += 1;
          continue;
        }
        end += 1;
        if (c === ch) break;
      }
      push(source.slice(index, end), { fg: palette.green });
      index = end;
      continue;
    }
    const number = rest.match(/^(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)/);
    if (number && (index === 0 || !/[A-Za-z0-9_]/.test(source[index - 1]))) {
      push(number[0], { fg: palette.orange });
      index += number[0].length;
      continue;
    }
    const ident = rest.match(/^[A-Za-z_$][A-Za-z0-9_$]*/);
    if (ident) {
      const word = ident[0];
      let style = defaultStyle;
      if (CODE_KEYWORDS.has(word)) style = { fg: palette.purple, bold: true };
      else if (/^[A-Z][A-Za-z0-9_]*$/.test(word) && word.length > 1) style = { fg: palette.cyan };
      else if (/^\s*\(/.test(source.slice(index + word.length))) style = { fg: palette.accent };
      push(word, style);
      index += word.length;
      continue;
    }
    if ("{}[]()".includes(ch)) {
      push(ch, { fg: palette.muted });
      index += 1;
      continue;
    }
    push(ch, defaultStyle);
    index += 1;
  }
  if (!tokens.length) return [{ text: " ", style: defaultStyle }];
  return tokens;
}

function diffStats(text) {
  let additions = 0;
  let deletions = 0;
  for (const line of String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n")) {
    if (/^\+(?!\+\+)/.test(line)) additions += 1;
    else if (/^-(?!--)/.test(line)) deletions += 1;
  }
  return { additions, deletions };
}

function renderDiffLines(text, width, palette = P) {
  const prefix = ansi({ fg: palette.faint }, "  │ ");
  const out = [];
  const lines = String(text == null ? "" : text).replace(/\r\n?/g, "\n").split("\n");
  for (const line of lines) {
    let style = { fg: palette.text };
    if (/^(?:\+\+\+|---)/.test(line)) style = { fg: palette.muted, bold: true };
    else if (/^@@/.test(line) || /^diff --git/.test(line)) style = { fg: palette.cyan, bold: true };
    else if (/^\+/.test(line)) style = { fg: palette.green };
    else if (/^-/.test(line)) style = { fg: palette.red };
    const tokens = [{ text: line || " ", style }];
    out.push(
      ...wrapTokens(tokens, width, {
        prefixFirst: prefix,
        prefixRest: prefix,
        keepLeadingSpaces: true,
      })
    );
  }
  return out;
}

function splitTableRow(line) {
  let value = line.trim();
  if (value.startsWith("|")) value = value.slice(1);
  if (value.endsWith("|")) value = value.slice(0, -1);
  const cells = [];
  let current = "";
  let escaped = false;
  for (const ch of value) {
    if (escaped) {
      current += ch;
      escaped = false;
      continue;
    }
    if (ch === "\\") {
      escaped = true;
      continue;
    }
    if (ch === "|") {
      cells.push(current.trim());
      current = "";
      continue;
    }
    current += ch;
  }
  cells.push(current.trim());
  return cells;
}

function renderTable(rows, width, palette = P) {
  if (!rows.length) return [];
  const parsed = rows.map((row) => ({
    cells: splitTableRow(row),
    header: false,
  }));
  if (parsed.length >= 2 && parsed[1].cells.every((cell) => /^:?-{2,}:?$/.test(cell.replace(/\s+/g, "")))) {
    parsed[0].header = true;
    parsed.splice(1, 1);
  }
  const columns = Math.max(...parsed.map((row) => row.cells.length));
  const colWidths = new Array(columns).fill(3);
  for (const row of parsed) {
    for (let c = 0; c < columns; c += 1) {
      const plain = inlinePlain(row.cells[c] || "");
      colWidths[c] = Math.max(colWidths[c], Math.min(28, wcwidth(plain)));
    }
  }
  const total = (w) => colWidths.reduce((sum, item) => sum + item, 0) + 3 * (columns - 1) + 2;
  while (total(colWidths) > width && Math.max(...colWidths) > 3) {
    const largest = colWidths.indexOf(Math.max(...colWidths));
    colWidths[largest] -= 1;
  }
  const out = [];
  let headerRendered = false;
  for (const row of parsed) {
    const cells = [];
    for (let c = 0; c < columns; c += 1) {
      const plain = inlinePlain(row.cells[c] || "");
      const style = row.header
        ? { fg: palette.accent2, bold: true }
        : { fg: palette.text };
      cells.push(ansi(style, padAnsi(plain, colWidths[c])));
    }
    out.push(truncateAnsi(`  ${cells.join(ansi({ fg: palette.border }, " │ "))}`, width));
    if (row.header && !headerRendered) {
      const separators = colWidths.map((w) => ansi({ fg: palette.border }, "─".repeat(w)));
      out.push(truncateAnsi(`  ${separators.join(ansi({ fg: palette.border }, "─┼─"))}`, width));
      headerRendered = true;
    }
  }
  return out;
}

const HTML_ENTITIES = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  ensp: " ",
  emsp: " ",
  thinsp: " ",
  copy: "©",
  reg: "®",
  trade: "™",
  hellip: "…",
  mdash: "—",
  ndash: "–",
  lsquo: "‘",
  rsquo: "’",
  ldquo: "“",
  rdquo: "”",
  laquo: "«",
  raquo: "»",
  bull: "•",
  middot: "·",
  times: "×",
  divide: "÷",
  deg: "°",
  plusmn: "±",
  check: "✓",
  cross: "✗",
  larr: "←",
  rarr: "→",
  uarr: "↑",
  darr: "↓",
  harr: "↔",
  star: "☆",
  starf: "★",
  shy: "",
};

const HTML_TAG_NAMES = new Set(
  (
    "a abbr address area article aside audio b base bdi bdo big blockquote body br button canvas caption " +
    "center cite code col colgroup data datalist dd del details dfn dialog dir div dl dt em embed fieldset " +
    "figcaption figure font footer form frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html i iframe " +
    "img input ins kbd label legend li link main map mark marquee menu meta meter nav noframes noscript " +
    "object ol optgroup option output p param picture plaintext pre progress q rp rt ruby s samp script " +
    "section select slot small source span strike strong style sub summary sup svg table tbody td template " +
    "textarea tfoot th thead time title tr track tt u ul var video wbr"
  )
    .split(/\s+/)
    .filter(Boolean)
);

function decodeHtmlEntities(text) {
  return String(text == null ? "" : text).replace(/&(#x[0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]+);/g, (match, body) => {
    if (body[0] === "#") {
      const hex = body[1] === "x" || body[1] === "X";
      const code = Number.parseInt(hex ? body.slice(2) : body.slice(1), hex ? 16 : 10);
      if (Number.isFinite(code) && code >= 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return match;
        }
      }
      return match;
    }
    const value = HTML_ENTITIES[body.toLowerCase()];
    return value != null ? value : match;
  });
}

function parseHtmlAttrs(attrText) {
  const attrs = {};
  const re = /([a-zA-Z_:][-a-zA-Z0-9_:.]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
  let match;
  while ((match = re.exec(String(attrText || "")))) {
    attrs[match[1].toLowerCase()] = match[2] != null ? match[2] : match[3] != null ? match[3] : match[4] != null ? match[4] : "";
  }
  return attrs;
}

const HTML_BOOLEAN_ATTRS_RE =
  /^\s+(?:checked|disabled|selected|readonly|required|hidden|open|controls|autoplay|loop|muted|defer|async|novalidate|multiple|reversed|ismap|default|inert)\s*$/i;

function stripKnownHtmlTags(text) {
  return String(text == null ? "" : text).replace(/<\/?([a-zA-Z][a-zA-Z0-9-]*)((?:\s+[^<>]*?)?)\/?>/g, (match, name, attrs) => {
    if (!HTML_TAG_NAMES.has(name.toLowerCase())) return match;
    const attrText = attrs || "";
    if (attrText.trim() && !attrText.includes("=") && !HTML_BOOLEAN_ATTRS_RE.test(attrText)) return match;
    return "";
  });
}

function imageMarkdownFromAttrs(attrs) {
  const src = decodeHtmlEntities(attrs.src || attrs["data-src"] || "").trim();
  const alt = decodeHtmlEntities(attrs.alt || attrs.title || "").trim();
  if (!src && !alt) return "";
  if (!src) return `**${alt}**`;
  return `![${alt || "image"}](${src})`;
}

function cleanInlineHtml(value) {
  let text = String(value == null ? "" : value).replace(/\u00a0/g, " ");
  text = text.replace(/<br\s*\/?>/gi, "\n");
  text = text.replace(/<img\b([^>]*?)\/?>/gi, (match, attrs) => imageMarkdownFromAttrs(parseHtmlAttrs(attrs)));
  text = text.replace(/<input\b([^>]*?)\/?>/gi, (match, attrs) => {
    const a = parseHtmlAttrs(attrs);
    if (String(a.type || "").toLowerCase() !== "checkbox") return "";
    return "checked" in a || a.checked != null ? "☑ " : "☐ ";
  });
  text = text.replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, (match, attrs, inner) => {
    const a = parseHtmlAttrs(attrs);
    const href = decodeHtmlEntities(a.href || "").trim();
    const label = cleanInlineHtml(inner).replace(/\s+/g, " ").trim() || href;
    return href ? `[${label}](${href})` : label;
  });
  text = text.replace(/<(?:strong|b)\b[^>]*>([\s\S]*?)<\/(?:strong|b)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `**${content}**` : content;
  });
  text = text.replace(/<(?:em|i)\b[^>]*>([\s\S]*?)<\/(?:em|i)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `*${content}*` : content;
  });
  text = text.replace(/<(?:del|s|strike)\b[^>]*>([\s\S]*?)<\/(?:del|s|strike)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `~~${content}~~` : content;
  });
  text = text.replace(/<(?:mark)\b[^>]*>([\s\S]*?)<\/mark\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `**${content}**` : content;
  });
  text = text.replace(/<(?:code|kbd|tt|samp)\b[^>]*>([\s\S]*?)<\/(?:code|kbd|tt|samp)\s*>/gi, (match, inner) => {
    const code = stripKnownHtmlTags(inner);
    if (!code) return "";
    return code.includes("`") ? code : `\`${code}\``;
  });
  text = stripKnownHtmlTags(text);
  return text;
}

function convertHtmlTable(body) {
  const rows = [];
  const rowRe = /<tr\b[^>]*>([\s\S]*?)<\/tr\s*>/gi;
  let rowMatch;
  while ((rowMatch = rowRe.exec(body))) {
    const cells = [];
    const cellRe = /<(t[hd])\b[^>]*>([\s\S]*?)<\/\1\s*>/gi;
    let cellMatch;
    while ((cellMatch = cellRe.exec(rowMatch[1]))) {
      const content = decodeHtmlEntities(cleanInlineHtml(cellMatch[2]))
        .replace(/\s*\n+\s*/g, " ")
        .replace(/\|/g, "\\|")
        .trim();
      cells.push(content);
    }
    if (cells.length) rows.push(cells);
  }
  if (!rows.length) return "\n\n";
  const columns = Math.max(...rows.map((row) => row.length));
  const normalized = rows.map((row) => [...row, ...new Array(columns - row.length).fill("")]);
  const lines = [
    `| ${normalized[0].join(" | ")} |`,
    `| ${new Array(columns).fill("---").join(" | ")} |`,
  ];
  for (let i = 1; i < normalized.length; i += 1) {
    lines.push(`| ${normalized[i].join(" | ")} |`);
  }
  return `\n\n${lines.join("\n")}\n\n`;
}

function convertHtmlListItems(body, ordered, start) {
  let counter = ordered ? start : 0;
  const items = [];
  const itemRe = /<li\b[^>]*>([\s\S]*?)<\/li\s*>/gi;
  let match;
  while ((match = itemRe.exec(body))) {
    const content = cleanInlineHtml(match[1]).replace(/\s*\n+\s*/g, " ").replace(/[ \t]{2,}/g, " ").trim();
    if (!content) continue;
    let prefix = "- ";
    if (ordered) {
      prefix = `${counter}. `;
      counter += 1;
    }
    items.push(`${prefix}${content}`);
  }
  if (!items.length) return "";
  return `\n\n${items.join("\n")}\n\n`;
}

function htmlToMarkdown(input) {
  let text = String(input == null ? "" : input);
  if (!/[<&]/.test(text)) return text;
  const placeholders = [];
  const stash = (value) => {
    placeholders.push(value);
    return `\u0000H${placeholders.length - 1}\u0000`;
  };
  text = text.replace(/\r\n?/g, "\n").replace(/\u00a0/g, " ");
  text = text.replace(/<!--[\s\S]*?-->/g, "");
  text = text.replace(/<(script|style|template)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, "");
  text = text.replace(/<details\b[^>]*>([\s\S]*?)<\/details\s*>/gi, (match, body) => {
    let summary = "";
    let rest = body;
    const summaryMatch = /<summary\b[^>]*>([\s\S]*?)<\/summary\s*>/i.exec(body);
    if (summaryMatch) {
      summary = decodeHtmlEntities(cleanInlineHtml(summaryMatch[1])).replace(/\s+/g, " ").trim();
      rest = body.replace(summaryMatch[0], "");
    }
    const inner = htmlToMarkdown(rest).trim();
    return stash(`\n\n${summary ? `**${summary}**\n\n` : ""}${inner}\n\n`);
  });
  text = text.replace(/<blockquote\b[^>]*>([\s\S]*?)<\/blockquote\s*>/gi, (match, body) => {
    const inner = htmlToMarkdown(body)
      .split("\n")
      .map((line) => line.replace(/\s+$/, ""))
      .filter((line, idx, arr) => line.trim() || (idx > 0 && idx < arr.length - 1));
    const quoted = inner.map((line) => (line.trim() ? `> ${line.replace(/^\s+/, "")}` : ">"));
    return stash(`\n\n${quoted.join("\n")}\n\n`);
  });
  text = text.replace(/<pre\b([^>]*)>([\s\S]*?)<\/pre\s*>/gi, (match, attrs, body) => {
    const a = parseHtmlAttrs(attrs);
    let lang = String(a["data-language"] || a.lang || "").trim();
    let content = body;
    const codeMatch = /<code\b([^>]*)>([\s\S]*?)<\/code\s*>/i.exec(body);
    if (codeMatch) {
      const ca = parseHtmlAttrs(codeMatch[1]);
      const languageMatch = /(?:language|lang)-([\w#+.-]+)/.exec(ca.class || "");
      if (languageMatch) lang = languageMatch[1];
      content = codeMatch[2];
    }
    content = decodeHtmlEntities(stripKnownHtmlTags(content.replace(/<br\s*\/?>/gi, "\n")));
    content = content.replace(/^\n+|\n+$/g, "");
    const fence = content.includes("```") ? "~~~" : "```";
    return stash(`\n\n${fence}${lang}\n${content}\n${fence}\n\n`);
  });
  text = text.replace(/<table\b[^>]*>([\s\S]*?)<\/table\s*>/gi, (match, body) => stash(convertHtmlTable(body)));
  text = text.replace(/(`+)(?!`)([\s\S]*?)\1/g, (match) => stash(decodeHtmlEntities(match)));
  text = text.replace(/<h([1-6])\b[^>]*>([\s\S]*?)<\/h\1\s*>/gi, (match, level, body) => {
    const content = cleanInlineHtml(body).replace(/\s+/g, " ").trim();
    return `\n\n${"#".repeat(Number(level))} ${content}\n\n`;
  });
  text = text.replace(/<ol\b([^>]*)>([\s\S]*?)<\/ol\s*>/gi, (match, attrs, body) => {
    const startAttr = Number.parseInt(parseHtmlAttrs(attrs).start, 10);
    return convertHtmlListItems(body, true, Number.isFinite(startAttr) ? startAttr : 1);
  });
  text = text.replace(/<ul\b[^>]*>([\s\S]*?)<\/ul\s*>/gi, (match, body) => convertHtmlListItems(body, false, 0));
  text = text.replace(/<li\b[^>]*>([\s\S]*?)<\/li\s*>/gi, (match, body) => {
    const content = cleanInlineHtml(body).replace(/\s*\n+\s*/g, " ").replace(/[ \t]{2,}/g, " ").trim();
    return content ? `\n- ${content}\n` : "";
  });
  text = text.replace(/<(?:code|kbd|tt|samp)\b[^>]*>([\s\S]*?)<\/(?:code|kbd|tt|samp)\s*>/gi, (match, inner) => {
    const code = stripKnownHtmlTags(inner);
    if (!code) return "";
    return code.includes("`") ? code : `\`${code}\``;
  });
  text = text.replace(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi, (match, attrs, inner) => {
    const a = parseHtmlAttrs(attrs);
    const href = decodeHtmlEntities(a.href || "").trim();
    const label = cleanInlineHtml(inner).replace(/\s+/g, " ").trim() || href;
    return href ? `[${label}](${href})` : label;
  });
  text = text.replace(/<img\b([^>]*?)\/?>/gi, (match, attrs) => imageMarkdownFromAttrs(parseHtmlAttrs(attrs)));
  text = text.replace(/<(?:strong|b)\b[^>]*>([\s\S]*?)<\/(?:strong|b)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `**${content}**` : content;
  });
  text = text.replace(/<(?:em|i)\b[^>]*>([\s\S]*?)<\/(?:em|i)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `*${content}*` : content;
  });
  text = text.replace(/<(?:del|s|strike)\b[^>]*>([\s\S]*?)<\/(?:del|s|strike)\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `~~${content}~~` : content;
  });
  text = text.replace(/<(?:mark)\b[^>]*>([\s\S]*?)<\/mark\s*>/gi, (match, inner) => {
    const content = cleanInlineHtml(inner);
    return content.trim() ? `**${content}**` : content;
  });
  text = text.replace(/<br\s*\/?>/gi, "\n");
  text = text.replace(/<hr\b[^>]*\/?>/gi, "\n\n---\n\n");
  text = text.replace(
    /<\/?(?:p|div|section|article|header|footer|main|aside|figure|figcaption|nav|dl|dt|dd|form|fieldset|address|summary)\b[^>]*>/gi,
    "\n\n"
  );
  text = text.replace(/<\/?(?:tr|thead|tbody|tfoot)\b[^>]*>/gi, "\n");
  text = text.replace(/<\/?(?:td|th)\b[^>]*>/gi, " ");
  text = stripKnownHtmlTags(text);
  text = decodeHtmlEntities(text).replace(/\u00a0/g, " ");
  text = text.replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n");
  text = text.replace(/\u0000H(\d+)\u0000/g, (match, idx) => placeholders[Number(idx)] || "");
  return text;
}

function preprocessMarkdown(source) {
  const text = String(source == null ? "" : source).replace(/\r\n?/g, "\n");
  const lines = text.split("\n");
  const out = [];
  let segment = [];
  let inFence = false;
  let fenceChar = "";
  const flush = () => {
    if (!segment.length) return;
    const converted = htmlToMarkdown(segment.join("\n"));
    out.push(...converted.split("\n"));
    segment = [];
  };
  for (const line of lines) {
    if (!inFence) {
      const open = /^\s*(`{3,}|~{3,})/.exec(line);
      if (open) {
        flush();
        inFence = true;
        fenceChar = open[1][0];
        out.push(line);
      } else {
        segment.push(line);
      }
    } else {
      out.push(line);
      if (new RegExp(`^\\s*${fenceChar}{3,}\\s*$`).test(line)) {
        inFence = false;
        fenceChar = "";
      }
    }
  }
  flush();
  return out.join("\n");
}

function renderMarkdown(text, width, palette = P) {
  const source = preprocessMarkdown(String(text == null ? "" : text));
  const lines = source.split("\n");
  const out = [];
  let index = 0;
  const addBlank = () => {
    if (out.length && out[out.length - 1] !== "") out.push("");
  };

  const renderCode = (code, lang) => {
    if (out.length && out[out.length - 1] !== "" && !out[out.length - 1].includes("╭─")) addBlank();
    const top =
      ansi({ fg: palette.faint }, "  ╭─") +
      (lang ? ` ${ansi({ fg: palette.accent2, bold: true }, lang)}` : "");
    out.push(top);
    const prefix = ansi({ fg: palette.faint }, "  │ ");
    if (!code.length) out.push(applyBg(prefix, palette.codeBg, width));
    for (const codeLine of code) {
      const tokens = highlightCodeLine(codeLine || " ", lang, palette);
      const wrapped = wrapTokens(tokens, width, {
        prefixFirst: prefix,
        prefixRest: prefix,
        keepLeadingSpaces: true,
      });
      for (const wrappedLine of wrapped) out.push(applyBg(wrappedLine, palette.codeBg, width));
    }
    out.push(ansi({ fg: palette.faint }, "  ╰─"));
  };

  const renderHeading = (level, content) => {
    const style =
      level <= 1
        ? { fg: palette.bright, bold: true }
        : level === 2
          ? { fg: palette.accent2, bold: true }
          : { fg: palette.bright, bold: true };
    const prefix =
      level === 1
        ? ansi({ fg: palette.accent, bold: true }, "▌ ")
        : level === 2
          ? ansi({ fg: palette.accent2, bold: true }, "▏ ")
          : "";
    const rest = level <= 2 ? "  " : "";
    out.push(...wrapTokens(parseInline(content, style), width, { prefixFirst: prefix, prefixRest: rest }));
  };

  const isTableSeparator = (value) =>
    /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(value);

  while (index < lines.length) {
    const line = lines[index];
    const fence = /^\s*(`{3,}|~{3,})\s*(.*)$/.exec(line);
    if (fence && !(fence[1][0] === "`" && fence[2].includes("`"))) {
      const marker = fence[1][0];
      const lang = (fence[2].trim().split(/\s+/)[0] || "").trim();
      const reFence = new RegExp(`^\\s*${marker}{3,}\\s*$`);
      index += 1;
      const code = [];
      while (index < lines.length && !reFence.test(lines[index])) {
        code.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      renderCode(code, lang);
      if (index < lines.length && lines[index].trim() !== "") addBlank();
      continue;
    }

    if (!line.trim()) {
      addBlank();
      index += 1;
      continue;
    }

    if (
      /^(?: {4}|\t)/.test(line) &&
      !/^\s*(?:[-*+]\s|\d+[.)]\s)/.test(line) &&
      (!out.length || out[out.length - 1] === "")
    ) {
      const code = [];
      while (index < lines.length) {
        const current = lines[index];
        if (!current.trim()) {
          let nextNonBlank = index + 1;
          while (nextNonBlank < lines.length && !lines[nextNonBlank].trim()) nextNonBlank += 1;
          if (nextNonBlank < lines.length && /^(?: {4}|\t)/.test(lines[nextNonBlank])) {
            code.push("");
            index += 1;
            continue;
          }
          break;
        }
        const stripped = /^(?: {4}|\t)(.*)$/.exec(current);
        if (!stripped) break;
        code.push(stripped[1]);
        index += 1;
      }
      renderCode(code, "");
      continue;
    }

    if (line.includes("|") && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
      const rows = [line, lines[index + 1]];
      index += 2;
      while (index < lines.length && lines[index].trim() && lines[index].includes("|")) {
        if (/^\s*(?:`{3,}|~{3,})/.test(lines[index])) break;
        rows.push(lines[index]);
        index += 1;
      }
      addBlank();
      out.push(...renderTable(rows, width, palette));
      continue;
    }

    if (/^\s*\|.*\|\s*$/.test(line)) {
      const rows = [];
      while (index < lines.length && /^\s*\|.*\|\s*$/.test(lines[index])) {
        rows.push(lines[index]);
        index += 1;
      }
      addBlank();
      out.push(...renderTable(rows, width, palette));
      continue;
    }

    const heading = /^\s*(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      renderHeading(heading[1].length, heading[2].replace(/\s+#+\s*$/, ""));
      index += 1;
      continue;
    }

    const nextLine = index + 1 < lines.length ? lines[index + 1] : null;
    const setextCandidate =
      nextLine != null && !/^\s*(?:>|[-*+]\s|\d+[.)]\s|\||#)/.test(line) && !/^\s*(?:[-*+_])(\s*\1){2,}\s*$/.test(line);
    if (setextCandidate && /^\s*=+\s*$/.test(nextLine)) {
      renderHeading(1, line.trim());
      index += 2;
      continue;
    }
    if (setextCandidate && /^\s*-{2,}\s*$/.test(nextLine)) {
      renderHeading(2, line.trim());
      index += 2;
      continue;
    }

    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      addBlank();
      const rule = "─".repeat(Math.min(Math.max(width - 2, 3), 48));
      out.push(
        `  ${gradientText(rule, palette.accent, palette.accent2)}`
      );
      addBlank();
      index += 1;
      continue;
    }

    const quote = /^\s*>\s?(.*)$/.exec(line);
    if (quote) {
      const quoteLines = [];
      while (index < lines.length) {
        const matched = /^\s*>\s?(.*)$/.exec(lines[index]);
        if (!matched) break;
        quoteLines.push(matched[1]);
        index += 1;
      }
      const innerWidth = Math.max(8, width - 4);
      const rendered = renderMarkdown(quoteLines.join("\n"), innerWidth, palette);
      const prefix = ansi({ fg: palette.accent2, bold: true }, "  ▕ ");
      if (rendered.length && out.length && out[out.length - 1] !== "") addBlank();
      for (const quoted of rendered) out.push(`${prefix}${quoted}`);
      continue;
    }

    const list = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(line);
    if (list) {
      const indentRaw = list[1].replace(/\t/g, "  ");
      const indent = Math.min(8, Math.floor(indentRaw.length / 2) * 2);
      let marker = list[2];
      let body = list[3];
      const task = /^\[([ xX])\]\s+(.*)$/.exec(body);
      let markerStyle = { fg: palette.accent, bold: true };
      if (task && /^[-*+]$/.test(marker)) {
        marker = task[1].toLowerCase() === "x" ? "☑" : "☐";
        markerStyle = {
          fg: task[1].toLowerCase() === "x" ? palette.green : palette.muted,
          bold: true,
        };
        body = task[2];
      } else if (/^\d/.test(marker)) {
        marker = marker.replace(/\)$/, ".");
        markerStyle = { fg: palette.accent2, bold: true };
      } else {
        marker = "•";
      }
      const markerWidth = wcwidth(marker);
      const base = " ".repeat(2 + indent);
      const prefix = ansi(markerStyle, `${base}${marker} `);
      const restPrefix = " ".repeat(2 + indent + markerWidth + 1);
      const bodies = [body];
      let pending = index + 1;
      while (pending < lines.length) {
        const candidate = lines[pending];
        if (!candidate.trim()) break;
        if (/^\s*(?:[-*+]\s|\d+[.)]\s|>|#{1,6}\s|`{3,}|~{3,}|\|)/.test(candidate)) break;
        if (/^\s*(?:[-*_])(\s*\1){2,}\s*$/.test(candidate)) break;
        bodies.push(candidate.trim());
        pending += 1;
      }
      for (let part = 0; part < bodies.length; part += 1) {
        const prefixFirst = part === 0 ? prefix : restPrefix;
        out.push(...wrapTokens(parseInline(bodies[part]), width, { prefixFirst, prefixRest: restPrefix }));
      }
      index = pending;
      continue;
    }

    out.push(...wrapTokens(parseInline(line), width));
    index += 1;
  }
  while (out.length && out[out.length - 1] === "") out.pop();
  return out;
}

function renderStyledLines(text, style, width) {
  const source = String(text == null ? "" : text).replace(/\r\n?/g, "\n");
  const parts = source.split("\n");
  const out = [];
  for (const part of parts) {
    if (!part) {
      out.push("");
      continue;
    }
    out.push(...wrapTokens([{ text: part, style: style || {} }], width));
  }
  return out;
}

function oneLine(value) {
  return String(value == null ? "" : value).replace(/\s+/g, " ").trim();
}

function clip(value, limit) {
  const text = String(value == null ? "" : value);
  if (text.length <= limit) return text;
  return `${text.slice(0, Math.max(0, limit - 1))}…`;
}

function describeToolArgs(tool, args) {
  const a = args && typeof args === "object" ? args : {};
  switch (tool) {
    case "run_shell":
      return clip(oneLine(a.command || a.cmd || ""), 96);
    case "read_file":
    case "read_range":
    case "write_file":
    case "list_dir":
    case "reference_digest":
      return clip(oneLine(a.path || ""), 96);
    case "edit_file":
    case "apply_patch":
    case "multi_edit": {
      const firstPath =
        a.path ||
        (Array.isArray(a.edits) && a.edits[0] && a.edits[0].path) ||
        (Array.isArray(a.files) && a.files[0] && a.files[0].path) ||
        "";
      return clip(oneLine(firstPath), 96);
    }
    case "grep":
      return clip([a.pattern ? `/${a.pattern}/` : "", a.path || ""].filter(Boolean).join(" "), 96);
    case "glob":
      return clip(oneLine(a.pattern || a.path || ""), 96);
    case "make_plan":
    case "update_plan":
      return clip(oneLine(a.title || ""), 96);
    case "task":
      return clip(oneLine(a.description || a.prompt || ""), 96);
    case "web_fetch":
      return clip(oneLine(a.url || ""), 96);
    case "ask_user":
      return clip(oneLine(a.question || ""), 96);
    case "delete_file":
    case "move_file":
      return clip(oneLine(a.path || a.source || a.target || ""), 96);
    default: {
      const keys = Object.keys(a);
      if (!keys.length) return "";
      const key = keys.find((item) => typeof a[item] === "string") || keys[0];
      const raw = typeof a[key] === "object" ? JSON.stringify(a[key]) : a[key];
      return clip(`${key}=${oneLine(raw)}`, 96);
    }
  }
}

function formatDuration(ms) {
  if (ms == null || !Number.isFinite(Number(ms))) return "";
  const value = Number(ms);
  if (value < 1000) return `${Math.max(0, Math.round(value))}ms`;
  if (value < 60000) return `${(value / 1000).toFixed(1)}s`;
  const minutes = Math.floor(value / 60000);
  const seconds = Math.round((value % 60000) / 1000);
  return `${minutes}m${String(seconds).padStart(2, "0")}s`;
}

function formatTokens(usage) {
  if (!usage || typeof usage !== "object") return "";
  const source = usage.session_total && typeof usage.session_total === "object" ? usage.session_total : usage;
  const context = Number(source.context_tokens || source.context || source.prompt || 0);
  const cost = Number(source.cost != null ? source.cost : source.cost_est || 0);
  const parts = [];
  if (context > 0) {
    if (context >= 1000000) parts.push(`${(context / 1000000).toFixed(1)}M tok`);
    else if (context >= 1000) parts.push(`${(context / 1000).toFixed(context >= 10000 ? 0 : 1)}k tok`);
    else parts.push(`${context} tok`);
  }
  if (cost > 0) {
    const formatted =
      cost < 0.01
        ? cost.toFixed(5).replace(/0+$/, "").replace(/\.$/, "")
        : cost.toFixed(3);
    parts.push(`$${formatted}`);
  }
  return parts.join(" · ");
}

function shortPath(value, cwd) {
  let pathValue = String(value || "");
  const home = require("os").homedir();
  if (pathValue === home) return "~";
  if (pathValue.startsWith(`${home}/`)) pathValue = `~${pathValue.slice(home.length)}`;
  const max = 42;
  if (wcwidth(pathValue) <= max) return pathValue;
  return `…${pathValue.slice(Math.max(0, pathValue.length - max + 1))}`;
}

function displayTitle(title, fallback = "新会话") {
  const value = String(title || "").trim();
  const defaults = new Set([
    "",
    "New task",
    "New coding task",
    "New plan",
    "Robot task",
    "New conversation",
    "Untitled",
    "新建任务",
    "新任务",
    "新对话",
    "新会话",
    "新建会话",
    "未命名会话",
    "新方案",
    "机器人任务",
  ]);
  return defaults.has(value) ? fallback : value;
}

function inputVisualLines(text, maxWidth) {
  const source = String(text == null ? "" : text);
  const width = Math.max(1, maxWidth);
  const segments = [];
  let pos = 0;
  while (pos <= source.length) {
    let newline = source.indexOf("\n", pos);
    if (newline < 0) newline = source.length;
    let segStart = pos;
    let visible = 0;
    let i = pos;
    while (i < newline) {
      const cp = source.codePointAt(i);
      const ch = String.fromCodePoint(cp);
      const cw = charWidth(cp);
      if (visible + cw > width && i > segStart) {
        segments.push({ start: segStart, end: i });
        segStart = i;
        visible = 0;
      }
      visible += cw;
      i += ch.length;
    }
    segments.push({ start: segStart, end: newline });
    if (newline >= source.length) break;
    pos = newline + 1;
  }
  return segments;
}

function findCursorSegment(text, segments, cursor) {
  if (!segments.length) return 0;
  const source = String(text == null ? "" : text);
  for (let i = 0; i < segments.length; i += 1) {
    const seg = segments[i];
    if (cursor < seg.end) return i;
    if (cursor === seg.end) {
      if (i === segments.length - 1) return i;
      if (source[seg.end] === "\n") return i;
      return i + 1;
    }
  }
  return segments.length - 1;
}

class InputParser {
  constructor(onKey) {
    this.onKey = onKey;
    this.buffer = "";
    this.paste = null;
    this.timer = null;
  }

  dispose() {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
  }

  feed(data) {
    if (this.timer) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.buffer += data;
    this.drain(false);
  }

  emitPaste() {
    const text = String(this.paste || "").replace(/\r\n?/g, "\n");
    this.paste = null;
    if (text) this.onKey({ name: "paste", text });
  }

  emitModifiedKey(code, mod) {
    const shift = !!(mod && ((mod - 1) & 1));
    const alt = !!(mod && ((mod - 1) & 2));
    const ctrl = !!(mod && ((mod - 1) & 4));
    if (code === 13) {
      this.onKey({ name: "enter", newline: mod > 1, shift, alt, ctrl });
      return;
    }
    if (code === 27) {
      this.onKey({ name: "escape" });
      return;
    }
    if (code === 9) {
      this.onKey({ name: "tab", shift });
      return;
    }
    if (code === 127 || code === 8) {
      this.onKey({ name: "backspace", ctrl, alt });
      return;
    }
    if (code === 32 && ctrl) {
      this.onKey({ name: "ctrl+space", ctrl: true });
      return;
    }
    if (code >= 32 && code <= 126) {
      const ch = String.fromCharCode(code);
      const lower = ch.toLowerCase();
      if (ctrl && /^[a-z]$/.test(lower)) {
        const map = {
          a: "ctrl+a",
          b: "ctrl+b",
          c: "ctrl+c",
          d: "ctrl+d",
          e: "ctrl+e",
          f: "ctrl+f",
          k: "ctrl+k",
          l: "ctrl+l",
          n: "ctrl+n",
          o: "ctrl+o",
          p: "ctrl+p",
          r: "ctrl+r",
          u: "ctrl+u",
          v: "ctrl+v",
          w: "ctrl+w",
          x: "ctrl+x",
        };
        if (map[lower]) this.onKey({ name: map[lower], ctrl: true });
        return;
      }
      if (alt) {
        this.onKey({ name: "char", text: ch, alt: true });
        return;
      }
      this.onKey({ name: "text", text: ch });
    }
  }

  emitCsi(paramsRaw, final) {
    const params = (paramsRaw || "").split(";").map((item) => Number.parseInt(item, 10) || 0);
    const first = params[0] || 0;
    const mod = params.length > 1 ? params[1] : 0;
    const shift = !!(mod && ((mod - 1) & 1));
    const alt = !!(mod && ((mod - 1) & 2));
    const ctrl = !!(mod && ((mod - 1) & 4));
    switch (final) {
      case "A":
        this.onKey({ name: "up", shift, alt, ctrl });
        break;
      case "B":
        this.onKey({ name: "down", shift, alt, ctrl });
        break;
      case "C":
        this.onKey({ name: "right", shift, alt, ctrl });
        break;
      case "D":
        this.onKey({ name: "left", shift, alt, ctrl });
        break;
      case "H":
        this.onKey({ name: "home" });
        break;
      case "F":
        this.onKey({ name: "end" });
        break;
      case "Z":
        this.onKey({ name: "tab", shift: true });
        break;
      case "~":
        if (first === 27 && params.length >= 3) {
          this.emitModifiedKey(params[2] || 0, params[1] || 0);
        } else if (first === 1 || first === 7) this.onKey({ name: "home" });
        else if (first === 2) this.onKey({ name: "pasteShortcut" });
        else if (first === 4 || first === 8) this.onKey({ name: "end" });
        else if (first === 3) this.onKey({ name: "delete" });
        else if (first === 5) this.onKey({ name: "pageup" });
        else if (first === 6) this.onKey({ name: "pagedown" });
        else if (first === 13) this.onKey({ name: "enter", newline: mod > 1 || shift, shift, ctrl });
        break;
      case "u":
        this.emitModifiedKey(first, mod);
        break;
      default:
        break;
    }
  }

  drain(flushing) {
    while (this.buffer.length) {
      if (this.paste !== null) {
        const end = this.buffer.indexOf("\x1b[201~");
        if (end < 0) {
          this.paste += this.buffer;
          this.buffer = "";
          if (flushing) this.emitPaste();
          return;
        }
        this.paste += this.buffer.slice(0, end);
        this.buffer = this.buffer.slice(end + 6);
        this.emitPaste();
        continue;
      }

      const source = this.buffer;
      if (source[0] === "\x1b") {
        if (source.startsWith("\x1b[200~")) {
          this.buffer = source.slice(6);
          this.paste = "";
          continue;
        }
        if (source.startsWith("\x1b]")) {
          const bel = source.indexOf("\x07", 2);
          const st = source.indexOf("\x1b\\", 2);
          let end = -1;
          let termLength = 1;
          if (bel >= 0 && (st < 0 || bel < st)) {
            end = bel;
            termLength = 1;
          } else if (st >= 0) {
            end = st;
            termLength = 2;
          }
          if (end < 0) {
            if (!flushing) return;
            this.buffer = "";
            continue;
          }
          const body = source.slice(2, end);
          this.buffer = source.slice(end + termLength);
          const osc = /^52;([^;]*);(.*)$/.exec(body);
          if (osc && osc[2] && osc[2] !== "?") {
            try {
              const text = Buffer.from(osc[2], "base64").toString("utf8");
              const normalized = text.replace(/\r\n?/g, "\n").replace(/\n+$/, "");
              if (normalized) this.onKey({ name: "clipboard", text: normalized });
            } catch {
              /* ignore malformed clipboard response */
            }
          }
          continue;
        }
        if (source.startsWith("\x1b[M")) {
          if (source.length < 6) {
            if (!flushing) return;
            this.buffer = "";
            continue;
          }
          const button = source.charCodeAt(3);
          this.buffer = source.slice(6);
          if (button === 96) this.onKey({ name: "wheelup" });
          else if (button === 97) this.onKey({ name: "wheeldown" });
          continue;
        }
        const csi = /^\x1b\[([0-9;?<>]*)([ -/]*)([@-~])/.exec(source);
        if (csi) {
          const paramsRaw = csi[1] || "";
          const final = csi[3];
          this.buffer = source.slice(csi[0].length);
          if (paramsRaw.startsWith("<")) {
            if (final === "M" || final === "m") {
              const parts = paramsRaw
                .slice(1)
                .split(";")
                .map((item) => Number.parseInt(item, 10) || 0);
              const button = parts[0] || 0;
              const x = parts[1] || 0;
              const y = parts[2] || 0;
              if ((button & 64) === 64) {
                const wheel = button & 3;
                if (wheel === 0) this.onKey({ name: "wheelup", x, y });
                else if (wheel === 1) this.onKey({ name: "wheeldown", x, y });
              } else {
                this.onKey({
                  name: "mouse",
                  button: button & 3,
                  x,
                  y,
                  pressed: final === "M",
                  motion: (button & 32) === 32,
                  ctrl: (button & 16) === 16,
                  alt: (button & 8) === 8,
                  shift: (button & 4) === 4,
                });
              }
            }
            continue;
          }
          this.emitCsi(paramsRaw, final);
          continue;
        }
        if (source.length >= 3 && source[1] === "O") {
          this.buffer = source.slice(3);
          this.onKey({ name: "ss3", sequence: source.slice(0, 3) });
          continue;
        }
        if (source.length === 1) {
          if (flushing) {
            this.buffer = "";
            this.onKey({ name: "escape" });
            return;
          }
          this.timer = setTimeout(() => {
            this.timer = null;
            const rest = this.buffer;
            this.buffer = "";
            if (!rest.startsWith("\x1b")) return;
            this.onKey({ name: "escape" });
            if (rest.length > 1) {
              this.buffer = rest.slice(1);
              this.drain(true);
            }
          }, 25);
          return;
        }
        const next = source[1];
        if (next === "\x1b") {
          this.buffer = source.slice(1);
          this.onKey({ name: "escape" });
          continue;
        }
        if (next === "\r" || next === "\n") {
          this.buffer = source.slice(2);
          this.onKey({ name: "enter", newline: true, alt: true });
          continue;
        }
        if (next === "\x7f" || next === "\b") {
          this.buffer = source.slice(2);
          this.onKey({ name: "deleteWord", alt: true });
          continue;
        }
        const rest = source.slice(1);
        const cp = rest.codePointAt(0);
        const ch = String.fromCodePoint(cp);
        this.buffer = rest.slice(ch.length);
        this.onKey({ name: "char", text: ch, alt: true });
        continue;
      }

      const ch = source[0];
      if (ch === "\r") {
        this.buffer = source.slice(1);
        this.onKey({ name: "enter" });
        continue;
      }
      if (ch === "\n") {
        this.buffer = source.slice(1);
        this.onKey({ name: "enter", newline: true, ctrl: true });
        continue;
      }
      if (ch === "\t") {
        this.buffer = source.slice(1);
        this.onKey({ name: "tab" });
        continue;
      }
      const code = ch.charCodeAt(0);
      if (code === 0x7f || code === 0x08) {
        this.buffer = source.slice(1);
        this.onKey({ name: "backspace" });
        continue;
      }
      if (code < 0x20) {
        this.buffer = source.slice(1);
        const map = {
          1: "ctrl+a",
          2: "ctrl+b",
          3: "ctrl+c",
          4: "ctrl+d",
          5: "ctrl+e",
          6: "ctrl+f",
          11: "ctrl+k",
          12: "ctrl+l",
          14: "ctrl+n",
          15: "ctrl+o",
          16: "ctrl+p",
          18: "ctrl+r",
          22: "ctrl+v",
          21: "ctrl+u",
          23: "ctrl+w",
          24: "ctrl+x",
        };
        const name = map[code];
        if (name) this.onKey({ name, ctrl: true });
        continue;
      }
      let run = "";
      while (this.buffer.length && this.buffer[0] !== "\x1b") {
        const cp = this.buffer.codePointAt(0);
        if (cp < 0x20 || cp === 0x7f) break;
        const char = String.fromCodePoint(cp);
        run += char;
        this.buffer = this.buffer.slice(char.length);
      }
      if (run) this.onKey({ name: "text", text: run });
      else this.buffer = this.buffer.slice(1);
    }
  }
}

module.exports = {
  ANSI_RE,
  TRUECOLOR,
  P,
  ansi,
  fgOpen,
  bgOpen,
  gradientText,
  stripAnsi,
  charWidth,
  wcwidth,
  truncateAnsi,
  padAnsi,
  applyBg,
  wrapTokens,
  wrapPlain,
  parseInline,
  inlinePlain,
  highlightCodeLine,
  diffStats,
  renderDiffLines,
  renderMarkdown,
  renderStyledLines,
  describeToolArgs,
  formatDuration,
  formatTokens,
  shortPath,
  displayTitle,
  inputVisualLines,
  findCursorSegment,
  InputParser,
};
