#!/usr/bin/env node

// tools/tc-design/src/cli.ts
import {
  closeSync,
  constants,
  existsSync,
  lstatSync,
  openSync,
  readdirSync,
  readFileSync as readFileSync2,
  realpathSync,
  rmSync,
  statSync as statSync2,
  writeSync
} from "node:fs";
import { createRequire } from "node:module";
import { basename, dirname, join, resolve as resolve2, sep } from "node:path";
import { pathToFileURL } from "node:url";

// libs/shared/contracts/src/lib/languages.ts
var LANGUAGES = ["ru", "en", "uk", "de", "es", "pl", "pt-BR"];

// libs/shared/contracts/src/lib/designs.ts
var DESIGN_FILE_LIMIT = 40;
var DESIGN_IMAGE_MAX_BYTES = 5 * 1024 * 1024;
var COMMIT_SHA = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;
function isCommitSha(value) {
  return typeof value === "string" && COMMIT_SHA.test(value);
}

// libs/shared/contracts/src/lib/design-registry.ts
var DESIGN_ICONS = [
  "check",
  "x",
  "minus",
  "chevron-right",
  "chevron-left",
  "chevron-down",
  "alert",
  "inbox",
  "search",
  "plus",
  "settings",
  "github",
  "pin",
  "grid",
  "chat",
  "board",
  "chart",
  "stack",
  "play",
  "archive",
  "external",
  "copy",
  "link",
  "help",
  "offline",
  "calendar",
  "sliders",
  "pause",
  "stop",
  "refresh",
  "clock",
  "key",
  "lock",
  "question",
  "tier-light",
  "tier-standard",
  "tier-heavy",
  "bell",
  "bell-off",
  "share",
  "more",
  "eye-off",
  "add-square",
  "paperclip",
  "pencil",
  "server",
  "flag",
  "gauge",
  "decisions",
  "hourglass",
  "file",
  "image",
  "download"
];
var TEXT = { kind: "text" };
var BOOL = { kind: "bool" };
var ICON = { kind: "enum", options: DESIGN_ICONS };
var enumOf = (...options) => ({ kind: "enum", options });
var intIn = (min, max) => ({ kind: "number", min, max, integer: true });
var NONE = [];
var DESIGN_COMPONENTS = {
  Button: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: {
      label: TEXT,
      variant: enumOf("primary", "secondary", "quiet", "danger"),
      size: enumOf("sm", "md"),
      icon: ICON,
      block: BOOL,
      loading: BOOL,
      off: BOOL,
      dot: BOOL
    },
    tokens: [
      "--accent",
      "--accent-contrast",
      "--border-strong",
      "--r-md",
      "--fs-sm",
      "--control-h",
      "--space-4"
    ]
  },
  IconButton: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    // `label` is the accessible name; the button shows the glyph only.
    props: { icon: ICON, label: TEXT, dot: BOOL },
    tokens: ["--icon-button-size", "--r-md", "--hover"]
  },
  Icon: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { name: ICON, size: enumOf("sm", "md", "lg", "xl"), label: TEXT },
    tokens: ["--icon-size"]
  },
  Chip: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { label: TEXT, tone: enumOf("neutral", "accent", "success", "warning", "danger"), dot: BOOL },
    tokens: ["--accent-soft", "--accent-text", "--chip-h", "--r-pill", "--fs-xs"]
  },
  CountBadge: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { count: intIn(0, 9999), label: TEXT },
    tokens: ["--accent", "--accent-contrast", "--count-h", "--r-pill"]
  },
  Card: {
    source: "kit",
    acceptsChildren: true,
    slots: ["kind", "number", "title", "meta", "action"],
    props: { stamp: enumOf("positive", "negative", "neutral"), seal: TEXT, flush: BOOL, live: BOOL },
    tokens: ["--surface", "--border", "--r-surface", "--shadow-1", "--pad-card", "--live-edge"]
  },
  Callout: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: { tone: enumOf("neutral", "success", "warning", "danger") },
    tokens: ["--warning-soft", "--warning-text", "--r-md", "--space-3"]
  },
  Banner: {
    source: "kit",
    acceptsChildren: false,
    slots: ["icon", "text", "actions"],
    props: { tone: enumOf("warning", "danger"), note: BOOL },
    tokens: ["--warning-soft", "--warning-text", "--border-w-strong"]
  },
  StatusCard: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: {
      tone: enumOf("neutral", "success", "warning", "danger"),
      loading: BOOL,
      loadingLabel: TEXT,
      live: BOOL
    },
    tokens: ["--surface", "--border", "--r-surface", "--pad-card", "--live-edge"]
  },
  StateBlock: {
    source: "kit",
    acceptsChildren: false,
    slots: ["action"],
    props: {
      kind: enumOf("empty", "error", "loading"),
      title: TEXT,
      description: TEXT,
      compact: BOOL,
      icon: ICON,
      stamp: TEXT
    },
    tokens: ["--text-2", "--font-display", "--space-6"]
  },
  Receipt: {
    source: "kit",
    acceptsChildren: false,
    slots: ["verb", "detail", "meta"],
    props: { tone: enumOf("positive", "negative", "neutral", "warning"), flush: BOOL },
    tokens: ["--stamp-size", "--success-text", "--text-2"]
  },
  Recommendation: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: { label: TEXT },
    tokens: ["--accent-soft", "--accent-text", "--r-md"]
  },
  PaperNote: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: {},
    tokens: ["--surface-2", "--shadow-2", "--card-tilt"]
  },
  Seal: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: {
      icon: ICON,
      label: TEXT,
      tone: enumOf("wax", "ink"),
      ink: enumOf("success", "warning", "danger", "neutral")
    },
    tokens: [
      "--chip-h",
      "--accent-soft",
      "--accent-text",
      "--success-text",
      "--warning-text",
      "--danger-text",
      "--text-2",
      "--ink-glow",
      "--card-tilt",
      "--border-w"
    ]
  },
  TopBar: {
    source: "kit",
    acceptsChildren: false,
    slots: ["leading", "title", "trailing"],
    props: { sticky: BOOL },
    tokens: ["--bg", "--border", "--z-chrome"]
  },
  List: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: { plain: BOOL, grid: BOOL },
    tokens: ["--surface", "--border", "--r-surface"]
  },
  ListHeading: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: {},
    tokens: ["--text-2", "--fs-xs", "--ls-caps"]
  },
  ListRow: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    // Rows never link out of the sandbox: `external` only draws the glyph.
    props: { label: TEXT, current: BOOL, disabled: BOOL, external: BOOL, muted: BOOL },
    tokens: ["--border", "--hover", "--space-3", "--pad-x"]
  },
  CheckRow: {
    source: "kit",
    acceptsChildren: false,
    slots: ["title", "detail"],
    props: { checked: BOOL, disabled: BOOL },
    tokens: ["--accent", "--border", "--space-3"]
  },
  Ledger: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: {},
    tokens: ["--ledger-label", "--border", "--space-2"]
  },
  LedgerRow: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: { label: TEXT },
    tokens: ["--text-2", "--fs-sm"]
  },
  Lane: {
    source: "kit",
    acceptsChildren: true,
    slots: ["action"],
    props: { heading: TEXT, count: intIn(0, 9999) },
    tokens: ["--bg-sunken", "--r-md", "--lane-cell-h"]
  },
  Switch: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { on: BOOL, label: TEXT, off: BOOL, locked: BOOL },
    tokens: ["--switch-w", "--switch-h", "--switch-thumb", "--accent", "--r-pill"]
  },
  Stats: {
    source: "kit",
    acceptsChildren: true,
    slots: NONE,
    props: { columns: intIn(1, 6) },
    tokens: ["--border", "--stat-min-w", "--space-4"]
  },
  Stat: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { label: TEXT, value: TEXT, sub: TEXT, tone: enumOf("neutral", "success", "danger"), icon: ICON },
    tokens: ["--font-display", "--fs-2xl", "--text-2", "--success-text"]
  },
  Meter: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { value: intIn(0, 1e6), max: intIn(1, 1e6) },
    tokens: ["--accent", "--bg-sunken", "--r-pill"]
  },
  LiveDot: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { tone: enumOf("accent", "success"), depth: enumOf("soft", "deep"), paused: BOOL },
    tokens: ["--accent", "--dot-size", "--dur-pulse"]
  },
  Spinner: {
    source: "kit",
    acceptsChildren: false,
    slots: NONE,
    props: { size: enumOf("sm", "lg") },
    tokens: ["--spinner-size", "--accent"]
  },
  // #781's graph node and the arrow between nodes, drawn from props alone.
  TeamGraphNode: {
    source: "domain",
    acceptsChildren: false,
    slots: NONE,
    props: {
      name: TEXT,
      family: enumOf("intake", "plan", "build", "check", "guard", "ship"),
      state: enumOf("idle", "queued", "working", "waiting"),
      line: TEXT,
      model: TEXT,
      chips: TEXT
    },
    tokens: ["--surface", "--border-strong", "--text", "--r-md"]
  },
  FlowArrow: {
    source: "domain",
    acceptsChildren: false,
    slots: NONE,
    props: { dir: enumOf("row", "col"), active: BOOL },
    tokens: ["--border-strong", "--accent"]
  }
};
function isDesignComponentName(value) {
  return typeof value === "string" && Object.hasOwn(DESIGN_COMPONENTS, value);
}
function designComponentSpecOf(name) {
  return DESIGN_COMPONENTS[name];
}

// libs/shared/contracts/src/lib/design-doc.ts
var DESIGN_DOC_SCHEMA = "tc-design/v1";
var DESIGN_DOC_MAX_BYTES = 512 * 1024;
var DESIGN_DOC_MAX_NODES = 4e3;
var DESIGN_DOC_MAX_DEPTH = 32;
var DESIGN_DOC_MAX_FRAMES = 64;
var DESIGN_TEXT_MAX = 2e3;
var DESIGN_LABEL_MAX = 200;
var DESIGN_SPACE_TOKENS = [
  "space-0",
  "space-1",
  "space-2",
  "space-3",
  "space-4",
  "space-5",
  "space-6",
  "space-7",
  "space-8",
  "space-10",
  "space-12",
  "space-16"
];
var DESIGN_TEXT_STYLES = [
  "display-xl",
  "display-lg",
  "title",
  "body",
  "body-sm",
  "caption",
  "mono"
];
var DESIGN_TEXT_COLORS = [
  "text",
  "text-2",
  "text-3",
  "accent-text",
  "success-text",
  "warning-text",
  "danger-text"
];
var DESIGN_SURFACES = ["none", "surface", "sunken", "night"];
var DESIGN_RADIUS_TOKENS = [
  "r-xs",
  "r-sm",
  "r-md",
  "r-lg",
  "r-pill",
  "r-round",
  "r-sheet",
  "r-surface"
];
var DESIGN_TOKENS = {
  space: DESIGN_SPACE_TOKENS,
  radius: DESIGN_RADIUS_TOKENS,
  textStyle: DESIGN_TEXT_STYLES,
  textColor: DESIGN_TEXT_COLORS,
  surface: DESIGN_SURFACES
};
var DESIGN_THEMES = ["light", "dark"];
var DESIGN_DEVICES = ["mac", "phone"];
var DESIGN_DEVICE_SIZE = {
  mac: { w: 1440, h: 900 },
  phone: { w: 375, h: 812 }
};
var DESIGN_CUSTOM_SIZE_LIMITS = { min: 240, maxW: 2560, maxH: 1600 };
var DESIGN_STACK_DIRS = ["row", "col"];
var DESIGN_ALIGNS = ["start", "center", "end", "stretch"];
var DESIGN_JUSTIFIES = ["start", "center", "end", "between"];
var DESIGN_GRID_MAX_COLUMNS = 12;
function designChildrenOf(node) {
  switch (node.type) {
    case "stack":
    case "grid":
      return node.children;
    case "component": {
      const slots = node.slots ?? {};
      const slotted = designComponentSpecOf(node.component).slots.flatMap((name) => slots[name] ?? []);
      return [...slotted, ...node.children ?? []];
    }
    case "text":
    case "slot":
      return [];
  }
}
function designFrameSize(device) {
  return typeof device === "string" ? DESIGN_DEVICE_SIZE[device] : device;
}

// libs/shared/contracts/src/lib/design-check.ts
var ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
var SLUG = /^[a-z0-9][a-z0-9-]{0,39}$/;
var ROUND = /^v[1-9][0-9]{0,2}$/;
var CONTROL = /[\u0000-\u0008\u000B-\u001F\u007F-\u009F]/;
var UNSAFE_TEXT = [
  { what: "HTML or a script", test: (text) => /<\/?[A-Za-z!?][^<>]*>/.test(text) },
  {
    what: "a script URL",
    test: (text) => /(?:javascript|vbscript):|data:[a-z]+\/[a-z0-9.+-]+/i.test(text)
  },
  { what: "a URL that is not https:", test: hasNonHttpsUrl },
  {
    what: "CSS",
    test: (text) => /\burl\s*\(|\bexpression\s*\(|@import\b|\{[^{}:]*:[^{};]*;[^{}]*\}/i.test(text)
  }
];
var SCHEME_CHAR = /[A-Za-z0-9+.\-_]/;
function hasNonHttpsUrl(text) {
  for (let end = text.indexOf("://"); end !== -1; end = text.indexOf("://", end + 3)) {
    let start = end;
    while (start > 0 && SCHEME_CHAR.test(text.charAt(start - 1))) start -= 1;
    if (text.slice(start, end).toLowerCase() !== "https") return true;
  }
  return false;
}
var DOC_KEYS = ["schema", "issue", "round", "title", "picked", "frames"];
var FRAME_KEYS = ["id", "name", "state", "device", "themes", "variant", "root"];
var BASE_KEYS = ["id", "type", "name", "hidden"];
var STACK_LAYOUT_KEYS = ["dir", "gap", "pad", "align", "justify", "wrap", "grow", "surface"];
var GRID_LAYOUT_KEYS = ["columns", "gap", "pad", "align", "grow", "surface"];
var Refusal = class extends Error {
  constructor(reason) {
    super(reason.detail);
    this.reason = reason;
  }
  reason;
};
function fail(code, path, detail, value) {
  const shown = value === void 0 ? {} : { value: value.slice(0, DESIGN_LABEL_MAX) };
  throw new Refusal({ code, path, detail, ...shown });
}
var at = (path, key) => typeof key === "number" ? `${path}[${key}]` : path === "" ? key : `${path}.${key}`;
function objectAt(value, path) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    fail("shape", path, "expected an object");
  }
  return value;
}
function arrayAt(value, path, min, max) {
  if (!Array.isArray(value)) fail("shape", path, "expected an array");
  if (value.length < min || value.length > max) fail("shape", path, `expected ${min}\u2013${max} items`);
  for (let index = 0; index < value.length; index += 1) {
    if (!(index in value)) fail("shape", at(path, index), "missing item");
  }
  return value;
}
function onlyKeys(object, allowed, path) {
  for (const key of Object.keys(object)) {
    if (!allowed.includes(key)) fail("shape", at(path, key), "unknown member", key);
  }
}
function isDesignNodeId(value) {
  return typeof value === "string" && ID.test(value);
}
function designTextProblemOf(value, max) {
  if (value.length > max && [...value].length > max)
    return { code: "shape", detail: `longer than ${max} characters` };
  if (CONTROL.test(value)) return { code: "shape", detail: "control characters are not allowed" };
  const unsafe = UNSAFE_TEXT.find(({ test }) => test(value));
  return unsafe === void 0 ? null : { code: "unsafe-text", detail: `text carries ${unsafe.what}` };
}
function textAt(value, path, max, allowEmpty) {
  if (typeof value !== "string") fail("shape", path, "expected a string");
  if (!allowEmpty && value.trim() === "") fail("shape", path, "expected non-empty text");
  const problem = designTextProblemOf(value, max);
  if (problem !== null) fail(problem.code, path, problem.detail);
  return value;
}
function patternAt(value, path, pattern, what) {
  if (typeof value !== "string" || !pattern.test(value)) fail("shape", path, `expected ${what}`);
  return value;
}
function boolAt(value, path) {
  if (typeof value !== "boolean") fail("shape", path, "expected true or false");
}
function optionalBoolAt(object, key, path) {
  if (Object.hasOwn(object, key)) boolAt(object[key], at(path, key));
}
function oneOf(value, list, path, code) {
  if (typeof value !== "string" || !list.includes(value)) {
    fail(code, path, `expected one of ${list.join(", ")}`, typeof value === "string" ? value : void 0);
  }
}
function integerIn(value, min, max, path) {
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) {
    fail("shape", path, `expected an integer ${min}\u2013${max}`);
  }
  return value;
}
function claimId(object, path, walk) {
  const id = patternAt(object["id"], at(path, "id"), ID, "an id of letters, digits, - and _ (\u2264 64)");
  if (walk.ids.has(id)) fail("duplicate-id", at(path, "id"), "id is used twice in the document", id);
  walk.ids.add(id);
}
function checkSurfaceAndSpacing(layout, path) {
  oneOf(layout["gap"], DESIGN_SPACE_TOKENS, at(path, "gap"), "unknown-token");
  oneOf(layout["pad"], DESIGN_SPACE_TOKENS, at(path, "pad"), "unknown-token");
  oneOf(layout["align"], DESIGN_ALIGNS, at(path, "align"), "shape");
  boolAt(layout["grow"], at(path, "grow"));
  oneOf(layout["surface"], DESIGN_SURFACES, at(path, "surface"), "unknown-token");
}
function checkStackLayout(value, path) {
  const layout = objectAt(value, path);
  onlyKeys(layout, STACK_LAYOUT_KEYS, path);
  oneOf(layout["dir"], DESIGN_STACK_DIRS, at(path, "dir"), "shape");
  oneOf(layout["justify"], DESIGN_JUSTIFIES, at(path, "justify"), "shape");
  boolAt(layout["wrap"], at(path, "wrap"));
  checkSurfaceAndSpacing(layout, path);
}
function checkGridLayout(value, path) {
  const layout = objectAt(value, path);
  onlyKeys(layout, GRID_LAYOUT_KEYS, path);
  const columns = arrayAt(layout["columns"], at(path, "columns"), 1, DESIGN_GRID_MAX_COLUMNS);
  columns.forEach(
    (share, index) => integerIn(share, 1, DESIGN_GRID_MAX_COLUMNS, at(at(path, "columns"), index))
  );
  checkSurfaceAndSpacing(layout, path);
}
function checkProp(spec, value, path, key) {
  const bad = (expected) => fail("bad-prop", path, `${key}: expected ${expected}`, key);
  switch (spec.kind) {
    case "text":
      if (typeof value !== "string") bad("text");
      textAt(value, path, spec.maxLength ?? DESIGN_LABEL_MAX, true);
      return;
    case "enum":
      if (typeof value !== "string" || !spec.options.includes(value))
        bad(`one of ${spec.options.join(", ")}`);
      return;
    case "bool":
      if (typeof value !== "boolean") bad("true or false");
      return;
    case "number":
      if (typeof value !== "number" || !Number.isFinite(value) || spec.integer && !Number.isInteger(value) || value < spec.min || value > spec.max) {
        bad(`${spec.integer ? "an integer" : "a number"} ${spec.min}\u2013${spec.max}`);
      }
      return;
  }
}
function checkChildren(value, path, depth, walk) {
  if (Array.isArray(value) && value.length > DESIGN_DOC_MAX_NODES) {
    fail("too-many-nodes", path, `more than ${DESIGN_DOC_MAX_NODES} nodes`);
  }
  const children = arrayAt(value, path, 0, DESIGN_DOC_MAX_NODES);
  children.forEach((child, index) => checkNode(child, at(path, index), depth + 1, walk));
}
function checkNode(value, path, depth, walk) {
  if (depth > DESIGN_DOC_MAX_DEPTH) fail("too-deep", path, `nested deeper than ${DESIGN_DOC_MAX_DEPTH}`);
  walk.nodes += 1;
  if (walk.nodes > DESIGN_DOC_MAX_NODES)
    fail("too-many-nodes", path, `more than ${DESIGN_DOC_MAX_NODES} nodes`);
  const node = objectAt(value, path);
  claimId(node, path, walk);
  if (Object.hasOwn(node, "name")) textAt(node["name"], at(path, "name"), DESIGN_LABEL_MAX, false);
  optionalBoolAt(node, "hidden", path);
  const type = node["type"];
  switch (type) {
    case "stack":
    case "grid":
      onlyKeys(node, [...BASE_KEYS, "layout", "children"], path);
      if (type === "stack") checkStackLayout(node["layout"], at(path, "layout"));
      else checkGridLayout(node["layout"], at(path, "layout"));
      checkChildren(node["children"], at(path, "children"), depth, walk);
      return;
    case "text":
      onlyKeys(node, [...BASE_KEYS, "text", "style", "color", "draft"], path);
      textAt(node["text"], at(path, "text"), DESIGN_TEXT_MAX, true);
      oneOf(node["style"], DESIGN_TEXT_STYLES, at(path, "style"), "unknown-token");
      oneOf(node["color"], DESIGN_TEXT_COLORS, at(path, "color"), "unknown-token");
      optionalBoolAt(node, "draft", path);
      return;
    case "slot":
      onlyKeys(node, [...BASE_KEYS, "label"], path);
      textAt(node["label"], at(path, "label"), DESIGN_TEXT_MAX, false);
      return;
    case "component":
      checkComponent(node, path, depth, walk);
      return;
    default:
      fail(
        "shape",
        at(path, "type"),
        "expected stack, grid, text, component or slot",
        typeof type === "string" ? type : void 0
      );
  }
}
function checkComponent(node, path, depth, walk) {
  onlyKeys(node, [...BASE_KEYS, "component", "props", "children", "slots"], path);
  const name = node["component"];
  if (!isDesignComponentName(name)) {
    fail(
      "unknown-component",
      at(path, "component"),
      "not in the component registry",
      typeof name === "string" ? name : void 0
    );
  }
  const spec = designComponentSpecOf(name);
  const propsPath = at(path, "props");
  const props = objectAt(node["props"], propsPath);
  for (const [key, value] of Object.entries(props)) {
    const propSpec = Object.hasOwn(spec.props, key) ? spec.props[key] : void 0;
    if (propSpec === void 0) fail("unknown-prop", at(propsPath, key), `${name} has no prop ${key}`, key);
    checkProp(propSpec, value, at(propsPath, key), key);
  }
  if (Object.hasOwn(node, "children")) {
    if (!spec.acceptsChildren)
      fail("children-not-allowed", at(path, "children"), `${name} takes no children`, name);
    checkChildren(node["children"], at(path, "children"), depth, walk);
  }
  if (Object.hasOwn(node, "slots")) {
    const slotsPath = at(path, "slots");
    for (const [slot, children] of Object.entries(objectAt(node["slots"], slotsPath))) {
      if (!spec.slots.includes(slot))
        fail("unknown-slot", at(slotsPath, slot), `${name} has no slot ${slot}`, slot);
      checkChildren(children, at(slotsPath, slot), depth, walk);
    }
  }
}
function checkDevice(value, path) {
  if (typeof value === "string") {
    oneOf(value, DESIGN_DEVICES, path, "shape");
    return;
  }
  const size = objectAt(value, path);
  onlyKeys(size, ["w", "h"], path);
  integerIn(size["w"], DESIGN_CUSTOM_SIZE_LIMITS.min, DESIGN_CUSTOM_SIZE_LIMITS.maxW, at(path, "w"));
  integerIn(size["h"], DESIGN_CUSTOM_SIZE_LIMITS.min, DESIGN_CUSTOM_SIZE_LIMITS.maxH, at(path, "h"));
}
function checkFrame(value, path, walk, frameIds) {
  const frame = objectAt(value, path);
  onlyKeys(frame, FRAME_KEYS, path);
  const id = patternAt(frame["id"], at(path, "id"), ID, "an id of letters, digits, - and _ (\u2264 64)");
  if (frameIds.has(id)) fail("duplicate-id", at(path, "id"), "frame id is used twice", id);
  frameIds.add(id);
  textAt(frame["name"], at(path, "name"), DESIGN_LABEL_MAX, false);
  patternAt(frame["state"], at(path, "state"), SLUG, "a lowercase slug (\u2264 40)");
  checkDevice(frame["device"], at(path, "device"));
  if (Object.hasOwn(frame, "themes")) {
    const themes = arrayAt(frame["themes"], at(path, "themes"), 1, DESIGN_THEMES.length);
    themes.forEach((theme, index) => oneOf(theme, DESIGN_THEMES, at(at(path, "themes"), index), "shape"));
    if (new Set(themes).size !== themes.length) fail("shape", at(path, "themes"), "a theme is listed twice");
  }
  const variant = Object.hasOwn(frame, "variant") ? patternAt(frame["variant"], at(path, "variant"), SLUG, "a lowercase slug (\u2264 40)") : null;
  const rootPath = at(path, "root");
  const root = objectAt(frame["root"], rootPath);
  if (root["type"] !== "stack" && root["type"] !== "grid")
    fail("shape", at(rootPath, "type"), "a frame root is a stack or a grid");
  checkNode(root, rootPath, 1, walk);
  return variant;
}
function checkDocument(value) {
  const doc = objectAt(value, "");
  if (doc["schema"] !== DESIGN_DOC_SCHEMA) {
    fail(
      "schema",
      "schema",
      `expected "${DESIGN_DOC_SCHEMA}"`,
      typeof doc["schema"] === "string" ? doc["schema"] : void 0
    );
  }
  onlyKeys(doc, DOC_KEYS, "");
  integerIn(doc["issue"], 1, Number.MAX_SAFE_INTEGER, "issue");
  patternAt(doc["round"], "round", ROUND, "a round such as v1");
  textAt(doc["title"], "title", DESIGN_LABEL_MAX, false);
  const picked = Object.hasOwn(doc, "picked") ? patternAt(doc["picked"], "picked", SLUG, "a lowercase slug (\u2264 40)") : null;
  const walk = { nodes: 0, ids: /* @__PURE__ */ new Set() };
  const frameIds = /* @__PURE__ */ new Set();
  const variants = /* @__PURE__ */ new Set();
  arrayAt(doc["frames"], "frames", 1, DESIGN_DOC_MAX_FRAMES).forEach((frame, index) => {
    const variant = checkFrame(frame, at("frames", index), walk, frameIds);
    if (variant !== null) variants.add(variant);
  });
  if (picked !== null && !variants.has(picked))
    fail("unknown-variant", "picked", "no frame has this variant", picked);
  return value;
}
function refused(reason) {
  return { ok: false, reason };
}
function tooLarge(bytes) {
  return bytes > DESIGN_DOC_MAX_BYTES ? refused({ code: "too-large", path: "", detail: `${bytes} bytes, over ${DESIGN_DOC_MAX_BYTES}` }) : null;
}
var utf8Bytes = (text) => new TextEncoder().encode(text).length;
function checkData(data) {
  try {
    return { ok: true, doc: checkDocument(data) };
  } catch (error) {
    if (error instanceof Refusal) return refused(error.reason);
    throw error;
  }
}
function checkDesignDoc(value) {
  let data;
  let json;
  try {
    data = structuredClone(value);
    json = JSON.stringify(data);
  } catch (error) {
    if (error instanceof DOMException && error.name === "DataCloneError") {
      return refused({ code: "shape", path: "", detail: "not plain JSON data" });
    }
    if (error instanceof RangeError) {
      return refused({ code: "too-deep", path: "", detail: `nested deeper than ${DESIGN_DOC_MAX_DEPTH}` });
    }
    throw error;
  }
  if (json === void 0) return refused({ code: "shape", path: "", detail: "expected an object" });
  return tooLarge(utf8Bytes(json)) ?? checkData(data);
}
function parseDesignDoc(text) {
  const large = tooLarge(utf8Bytes(text));
  if (large !== null) return large;
  let value;
  try {
    value = JSON.parse(text);
  } catch (error) {
    if (error instanceof SyntaxError) return refused({ code: "not-json", path: "", detail: error.message });
    if (error instanceof RangeError) {
      return refused({ code: "too-deep", path: "", detail: `nested deeper than ${DESIGN_DOC_MAX_DEPTH}` });
    }
    throw error;
  }
  return checkData(value);
}

// libs/shared/contracts/src/lib/design-renderer-protocol.ts
var DESIGN_RENDERER_PATH = "/design-renderer/";
function designRendererPolicyOf(scriptHash) {
  return [
    "default-src 'none'",
    `script-src ${scriptHash}`,
    // Angular adds component styles as <style> elements at run time; nothing can load through it (no network).
    "style-src 'unsafe-inline'",
    "font-src data:",
    "img-src data:",
    "connect-src 'none'",
    "frame-src 'none'",
    "worker-src 'none'",
    "manifest-src 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'self'",
    "sandbox allow-scripts"
  ].join("; ");
}
var DESIGN_PROTOCOL_VERSION = 1;
var DESIGN_LANGS = LANGUAGES;

// libs/shared/contracts/src/lib/design-revision.ts
var DESIGN_REVISION_OPS_MAX_BYTES = 64 * 1024;
var DESIGN_REVISION_COMMENTS_MAX_BYTES = 64 * 1024;
var DESIGN_REVISION_WORDS_MAX_BYTES = 192 * 1024;
var DESIGN_REVISION_MAX_OPS = 500;
var DESIGN_REVISION_MAX_COMMENTS = 50;
var DESIGN_REVISION_COMMENT_MAX = 1e3;
var DESIGN_REVISION_NOTE_MAX = 1e3;
var DESIGN_REVISION_BODY_MAX_BYTES = 192 * 1024;
var ROUND2 = /^v[1-9][0-9]{0,2}$/;
var COMMENT_ID = /^c[0-9]{1,4}$/;
var DESIGN_STACK_LAYOUT_KEYS = [
  "dir",
  "gap",
  "pad",
  "align",
  "justify",
  "wrap",
  "grow",
  "surface"
];
var DESIGN_GRID_LAYOUT_KEYS = ["columns", "gap", "pad", "align", "grow", "surface"];
var DESIGN_OP_KINDS = [
  "setText",
  "setProp",
  "setLayout",
  "move",
  "hide",
  "delete"
];
var InputRefusal = class extends Error {
  constructor(field, detail) {
    super(detail);
    this.field = field;
    this.detail = detail;
  }
  field;
  detail;
};
function refuse(field, detail) {
  throw new InputRefusal(field, detail);
}
function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function objectOf(value, field, keys) {
  if (!isRecord(value)) refuse(field, "expected an object");
  for (const key of Object.keys(value)) {
    if (!keys.includes(key)) refuse(`${field}.${key}`, "unknown member");
  }
  return value;
}
function textOf(value, field, max) {
  if (typeof value !== "string") refuse(field, "expected a string");
  if (value.trim() === "") refuse(field, "expected non-empty text");
  const problem = designTextProblemOf(value, max);
  if (problem !== null) refuse(field, problem.detail);
  return value;
}
function idOf(value, field) {
  if (!isDesignNodeId(value)) refuse(field, "expected a node id");
  return value;
}
function layoutValueOf(value, field) {
  if (typeof value === "string" || typeof value === "boolean") return value;
  if (Array.isArray(value) && value.length >= 1 && value.length <= DESIGN_GRID_MAX_COLUMNS && value.every((share) => Number.isInteger(share))) {
    return value;
  }
  return refuse(field, "expected a token, true or false, or grid columns");
}
function opOf(value, field) {
  if (!isRecord(value)) refuse(field, "expected an object");
  const id = (keys) => {
    objectOf(value, field, ["op", "id", ...keys]);
    return idOf(value["id"], `${field}.id`);
  };
  switch (value["op"]) {
    case "setText":
      if (typeof value["text"] !== "string") refuse(`${field}.text`, "expected a string");
      return {
        op: "setText",
        id: id(["text"]),
        text: textOrEmpty(value["text"], `${field}.text`, DESIGN_TEXT_MAX)
      };
    case "setProp": {
      const target = id(["key", "value"]);
      const key = value["key"];
      if (typeof key !== "string" || !/^[a-zA-Z][a-zA-Z0-9]{0,39}$/.test(key))
        refuse(`${field}.key`, "expected a prop name");
      const raw = value["value"];
      if (raw !== null && typeof raw !== "string" && typeof raw !== "boolean" && typeof raw !== "number") {
        refuse(`${field}.value`, "expected text, a number, true, false or null");
      }
      const prop = typeof raw === "string" ? textOrEmpty(raw, `${field}.value`, DESIGN_TEXT_MAX) : raw;
      return { op: "setProp", id: target, key, value: prop };
    }
    case "setLayout": {
      const target = id(["key", "value"]);
      const key = value["key"];
      if (typeof key !== "string" || ![...DESIGN_STACK_LAYOUT_KEYS, ...DESIGN_GRID_LAYOUT_KEYS].includes(key)) {
        refuse(`${field}.key`, "expected a layout member");
      }
      return {
        op: "setLayout",
        id: target,
        key,
        value: layoutValueOf(value["value"], `${field}.value`)
      };
    }
    case "move": {
      const target = id(["index"]);
      const index = value["index"];
      if (typeof index !== "number" || !Number.isInteger(index) || index < 0 || index > 4e3) {
        refuse(`${field}.index`, "expected a position");
      }
      return { op: "move", id: target, index };
    }
    case "hide": {
      const target = id(["hidden"]);
      if (typeof value["hidden"] !== "boolean") refuse(`${field}.hidden`, "expected true or false");
      return { op: "hide", id: target, hidden: value["hidden"] };
    }
    case "delete":
      return { op: "delete", id: id([]) };
    default:
      return refuse(`${field}.op`, `expected one of ${DESIGN_OP_KINDS.join(", ")}`);
  }
}
function textOrEmpty(value, field, max) {
  const problem = designTextProblemOf(value, max);
  if (problem !== null) refuse(field, problem.detail);
  return value;
}
function commentOf(value, field) {
  const comment = objectOf(value, field, ["id", "target", "text"]);
  const id = comment["id"];
  if (typeof id !== "string" || !COMMENT_ID.test(id))
    refuse(`${field}.id`, "expected a comment id such as c1");
  return {
    id,
    target: idOf(comment["target"], `${field}.target`),
    text: textOf(comment["text"], `${field}.text`, DESIGN_REVISION_COMMENT_MAX)
  };
}
var utf8Bytes2 = (text) => new TextEncoder().encode(text).length;
function guarded(read) {
  try {
    return { ok: true, value: read() };
  } catch (error) {
    if (error instanceof InputRefusal) return { ok: false, field: error.field, detail: error.detail };
    throw error;
  }
}
function checkDesignRevisionInput(value) {
  return guarded(() => {
    const body = objectOf(value, "body", ["round", "baseSha", "ops", "comments", "note"]);
    const round = body["round"];
    if (typeof round !== "string" || !ROUND2.test(round)) refuse("round", "expected a round such as v1");
    const baseSha = body["baseSha"];
    if (!isCommitSha(baseSha)) refuse("baseSha", "expected a commit sha");
    const rawOps = body["ops"];
    if (!Array.isArray(rawOps) || rawOps.length > DESIGN_REVISION_MAX_OPS) {
      refuse("ops", `expected at most ${DESIGN_REVISION_MAX_OPS} ops`);
    }
    const rawComments = body["comments"];
    if (!Array.isArray(rawComments) || rawComments.length > DESIGN_REVISION_MAX_COMMENTS) {
      refuse("comments", `expected at most ${DESIGN_REVISION_MAX_COMMENTS} comments`);
    }
    const ops = rawOps.map((op, index) => opOf(op, `ops[${index}]`));
    const comments = rawComments.map((comment, index) => commentOf(comment, `comments[${index}]`));
    if (ops.length === 0 && comments.length === 0)
      refuse("ops", "a revision has at least one change or comment");
    if (new Set(comments.map((comment) => comment.id)).size !== comments.length) {
      refuse("comments", "a comment id is used twice");
    }
    if (utf8Bytes2(JSON.stringify(ops)) > DESIGN_REVISION_OPS_MAX_BYTES) {
      refuse("ops", `larger than ${DESIGN_REVISION_OPS_MAX_BYTES} bytes`);
    }
    if (utf8Bytes2(JSON.stringify(comments)) > DESIGN_REVISION_COMMENTS_MAX_BYTES) {
      refuse("comments", `larger than ${DESIGN_REVISION_COMMENTS_MAX_BYTES} bytes`);
    }
    const rawNote = body["note"];
    const note = rawNote === void 0 || rawNote === null || typeof rawNote === "string" && rawNote.trim() === "" ? null : textOf(rawNote, "note", DESIGN_REVISION_NOTE_MAX);
    return { round, baseSha, ops, comments, note };
  });
}
var REF_TEXT_MAX = 40;
function shortText(text) {
  const points = [...text.replace(/\s+/g, " ").trim()];
  return points.length > REF_TEXT_MAX ? `${points.slice(0, REF_TEXT_MAX - 1).join("")}\u2026` : points.join("");
}
var MAIN_PROPS = ["label", "title", "name", "text", "value"];
function designNodeRefOf(node) {
  let text = null;
  if (node.type === "text") text = node.text;
  else if (node.type === "slot") text = node.label;
  else if (node.type === "component") {
    const main = MAIN_PROPS.map((key) => node.props[key]).find(
      (value) => typeof value === "string" && value !== ""
    );
    text = typeof main === "string" ? main : null;
  }
  return {
    id: node.id,
    type: node.type,
    component: node.type === "component" ? node.component : null,
    name: node.name ?? null,
    text: text === null || text.trim() === "" ? null : shortText(text)
  };
}
function designNodePlacesOf(doc) {
  const places = /* @__PURE__ */ new Map();
  const walk = (frame, node, parent) => {
    const siblings = parent === null ? null : ownChildrenOf(parent);
    const index = siblings === null ? -1 : siblings.indexOf(node);
    places.set(node.id, { frame, node, parent, index: index === -1 ? null : index });
    for (const child of designChildrenOf(node)) walk(frame, child, node);
  };
  for (const frame of doc.frames) walk(frame, frame.root, null);
  return places;
}
function ownChildrenOf(node) {
  if (node.type === "stack" || node.type === "grid") return node.children;
  if (node.type === "component") return node.children ?? null;
  return null;
}
function mapNode(doc, id, change) {
  const map = (node) => {
    if (node.id === id) return change(node);
    switch (node.type) {
      case "stack":
      case "grid": {
        const children = mapList(node.children, map);
        return children === node.children ? node : { ...node, children };
      }
      case "component": {
        const children = node.children === void 0 ? void 0 : mapList(node.children, map);
        let slots = node.slots;
        if (slots !== void 0) {
          const next = {};
          let changed2 = false;
          for (const [name, list] of Object.entries(slots)) {
            next[name] = mapList(list, map);
            changed2 ||= next[name] !== list;
          }
          if (changed2) slots = next;
        }
        if (children === node.children && slots === node.slots) return node;
        return {
          ...node,
          ...children === void 0 ? {} : { children },
          ...slots === void 0 ? {} : { slots }
        };
      }
      case "text":
      case "slot":
        return node;
    }
  };
  let changed = false;
  const frames = doc.frames.map((frame) => {
    const root = map(frame.root);
    if (root === frame.root) return frame;
    changed = true;
    return { ...frame, root };
  });
  return changed ? { ...doc, frames } : doc;
}
function mapList(list, map) {
  let changed = false;
  const next = [];
  for (const child of list) {
    const mapped = map(child);
    if (mapped !== child) changed = true;
    if (mapped !== null) next.push(mapped);
  }
  return changed ? next : list;
}
function layoutWord(value) {
  if (value === void 0) return "\u2014";
  return Array.isArray(value) ? value.join(":") : String(value);
}
var LAYOUT_ENUMS = {
  dir: DESIGN_STACK_DIRS,
  gap: DESIGN_SPACE_TOKENS,
  pad: DESIGN_SPACE_TOKENS,
  align: DESIGN_ALIGNS,
  justify: DESIGN_JUSTIFIES,
  surface: DESIGN_SURFACES
};
var OpRefusal = class extends Error {
};
function refuseOp(detail) {
  throw new OpRefusal(detail);
}
function applyOp(doc, op) {
  const place = designNodePlacesOf(doc).get(op.id) ?? refuseOp(`no block ${op.id} in the round`);
  const { node, parent } = place;
  const ref = designNodeRefOf(node);
  switch (op.op) {
    case "setText": {
      if (node.type !== "text") refuseOp(`${op.id} is not a text block`);
      if (node.text === op.text) refuseOp(`${op.id} already says that`);
      return {
        doc: mapNode(doc, op.id, (n) => ({ ...n, text: op.text, draft: true })),
        fact: { op: "setText", node: ref, before: node.text, after: op.text }
      };
    }
    case "setProp": {
      if (node.type !== "component") refuseOp(`${op.id} is not a component`);
      const spec = designComponentSpecOf(node.component);
      if (!Object.hasOwn(spec.props, op.key)) refuseOp(`${node.component} has no prop ${op.key}`);
      const before = Object.hasOwn(node.props, op.key) ? node.props[op.key] ?? null : null;
      if (before === op.value) refuseOp(`${op.id} already has that ${op.key}`);
      const props = { ...node.props };
      if (op.value === null) delete props[op.key];
      else props[op.key] = op.value;
      return {
        doc: mapNode(doc, op.id, (n) => ({ ...n, props })),
        fact: { op: "setProp", node: ref, key: op.key, before, after: op.value }
      };
    }
    case "setLayout": {
      if (node.type !== "stack" && node.type !== "grid") refuseOp(`${op.id} is not a stack or a grid`);
      const keys = node.type === "stack" ? DESIGN_STACK_LAYOUT_KEYS : DESIGN_GRID_LAYOUT_KEYS;
      if (!keys.includes(op.key)) refuseOp(`a ${node.type} has no layout ${op.key}`);
      const options = LAYOUT_ENUMS[op.key];
      if (options !== void 0 && (typeof op.value !== "string" || !options.includes(op.value))) {
        refuseOp(`${op.key}: expected one of ${options.join(", ")}`);
      }
      if ((op.key === "wrap" || op.key === "grow") && typeof op.value !== "boolean") {
        refuseOp(`${op.key}: expected true or false`);
      }
      if (op.key === "columns" && !Array.isArray(op.value)) refuseOp("columns: expected fr shares");
      const layout = node.layout;
      const before = layout[op.key];
      if (layoutWord(before) === layoutWord(op.value)) refuseOp(`${op.id} already has that ${op.key}`);
      return {
        doc: mapNode(
          doc,
          op.id,
          (n) => ({ ...n, layout: { ...layout, [op.key]: op.value } })
        ),
        fact: {
          op: "setLayout",
          node: ref,
          key: op.key,
          before: layoutWord(before),
          after: layoutWord(op.value)
        }
      };
    }
    case "move": {
      if (parent === null) refuseOp(`${op.id} is a frame root`);
      const siblings = place.index === null ? null : ownChildrenOf(parent);
      if (siblings === null || place.index === null) refuseOp(`${op.id} fills a slot and keeps its place`);
      if (op.index >= siblings.length) refuseOp(`${op.id} has ${siblings.length} places`);
      if (op.index === place.index) refuseOp(`${op.id} is already there`);
      const list = [...siblings];
      list.splice(place.index, 1);
      list.splice(op.index, 0, node);
      return {
        doc: mapNode(doc, parent.id, (n) => ({ ...n, children: list })),
        fact: {
          op: "move",
          node: ref,
          parent: designNodeRefOf(parent),
          from: place.index + 1,
          to: op.index + 1,
          count: siblings.length
        }
      };
    }
    case "hide": {
      if (parent === null) refuseOp(`${op.id} is a frame root`);
      if (node.hidden === true === op.hidden)
        refuseOp(`${op.id} is already ${op.hidden ? "hidden" : "shown"}`);
      return {
        doc: mapNode(doc, op.id, (n) => {
          const { hidden: _hidden, ...rest } = n;
          return op.hidden ? { ...rest, hidden: true } : rest;
        }),
        fact: { op: "hide", node: ref, hidden: op.hidden }
      };
    }
    case "delete": {
      if (parent === null) refuseOp(`${op.id} is a frame root`);
      return { doc: mapNode(doc, op.id, () => null), fact: { op: "delete", node: ref } };
    }
  }
}
function replayDesignOps(doc, ops) {
  let current = doc;
  const applied = [];
  const failed = [];
  for (const [index, op] of ops.entries()) {
    try {
      current = applyOp(current, op).doc;
      applied.push(index);
    } catch (error) {
      if (!(error instanceof OpRefusal)) throw error;
      failed.push(index);
    }
  }
  return { doc: current, applied, failed };
}

// tools/tc-design/src/apply-revision.ts
function isRecord2(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function parsedJson(text) {
  try {
    return { ok: true, value: JSON.parse(text) };
  } catch (error) {
    if (error instanceof SyntaxError) return { ok: false };
    throw error;
  }
}
function wordsOf(words, opCount, commentCount) {
  const lines = Array.isArray(words) && words.length === opCount + commentCount && words.every((line) => typeof line === "string") ? words : null;
  return (index) => lines?.[index] ?? `ops[${String(index)}]`;
}
function applyRevision(docText, revisionText) {
  const parsedDoc = parseDesignDoc(docText);
  if (!parsedDoc.ok) {
    const { code, path, detail } = parsedDoc.reason;
    return {
      ok: false,
      detail: `the design is invalid: ${code}${path === "" ? "" : ` at ${path}`}: ${detail}`
    };
  }
  const raw = parsedJson(revisionText);
  if (!raw.ok || !isRecord2(raw.value)) {
    return { ok: false, detail: "the revision is not a JSON object" };
  }
  const revision = raw.value;
  const input = checkDesignRevisionInput({
    round: revision["round"],
    baseSha: revision["baseSha"],
    ops: revision["ops"],
    comments: revision["comments"],
    note: revision["note"] ?? null
  });
  if (!input.ok) {
    return { ok: false, detail: `the revision is invalid at ${input.field}: ${input.detail}` };
  }
  const { round, ops, comments, note } = input.value;
  if (round !== parsedDoc.doc.round) {
    return {
      ok: false,
      detail: `the revision is for round ${round}, the design is round ${parsedDoc.doc.round}`
    };
  }
  const replayed = replayDesignOps(parsedDoc.doc, ops);
  const checked = checkDesignDoc(replayed.doc);
  if (!checked.ok) {
    const { code, path, detail } = checked.reason;
    return {
      ok: false,
      detail: `the revised design is invalid: ${code}${path === "" ? "" : ` at ${path}`}: ${detail}`
    };
  }
  const words = wordsOf(revision["words"], ops.length, comments.length);
  const line = (index) => ({ index, words: words(index) });
  return {
    ok: true,
    doc: checked.doc,
    applied: replayed.applied.map(line),
    failed: replayed.failed.map(line),
    comments,
    note
  };
}
function designFileTextOf(doc) {
  return `${JSON.stringify(doc, null, 2)}
`;
}

// tools/tc-design/src/check-files.ts
import { globSync, readFileSync, statSync } from "node:fs";
import { resolve } from "node:path";
var GLOB = /[*?[{]/;
function filesOf(patterns, cwd) {
  const files = /* @__PURE__ */ new Set();
  const missing = [];
  for (const pattern of patterns) {
    if (GLOB.test(pattern)) {
      for (const file of globSync(pattern, { cwd })) files.add(file);
    } else if (isFile(resolve(cwd, pattern))) {
      files.add(pattern);
    } else {
      missing.push(pattern);
    }
  }
  return { files: [...files].sort(), missing };
}
function isFile(path) {
  try {
    return statSync(path).isFile();
  } catch (error) {
    if (isNodeError(error) && (error.code === "ENOENT" || error.code === "ENOTDIR")) return false;
    throw error;
  }
}
function isNodeError(error) {
  return error instanceof Error && "code" in error;
}
function checkFile(file, cwd) {
  const path = resolve(cwd, file);
  const size = statSync(path).size;
  if (size > DESIGN_DOC_MAX_BYTES) {
    return {
      file,
      ok: false,
      reason: { code: "too-large", path: "", detail: `${size} bytes, over ${DESIGN_DOC_MAX_BYTES}` }
    };
  }
  const result = parseDesignDoc(readFileSync(path, "utf8"));
  return result.ok ? { file, ok: true } : { file, ok: false, reason: result.reason };
}

// libs/shared/script-hash/src/lib/script-hash.mjs
import { createHash } from "node:crypto";
function scriptHashOf(code) {
  return `'sha256-${createHash("sha256").update(code, "utf8").digest("base64")}'`;
}

// tools/tc-design/src/shoot.ts
var SHOT_FILE = /^(?:mac|phone|custom)-\d{2}-[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}-(?:light|dark)\.png$/;
var SHOTS_MAX = DESIGN_FILE_LIMIT - 2;
function deviceWordOf(frame) {
  return typeof frame.device === "string" ? frame.device : "custom";
}
function shotsOf(doc) {
  return doc.frames.flatMap((frame, index) => {
    const device = deviceWordOf(frame);
    const number = String(index + 1).padStart(2, "0");
    const stem = `${device}-${number}-${frame.id.replaceAll(":", "_")}`;
    return (frame.themes ?? DESIGN_THEMES).map((theme) => {
      const file = `${stem}-${theme}.png`;
      const picked = doc.picked !== void 0 && frame.variant === doc.picked;
      return {
        file,
        frameId: frame.id,
        theme,
        size: designFrameSize(frame.device),
        entry: {
          file,
          title: frame.name,
          ...device === "custom" ? {} : { device },
          theme,
          state: frame.state,
          ...frame.variant === void 0 ? {} : { variant: frame.variant },
          ...picked ? { picked: true } : {}
        }
      };
    });
  });
}
function screensJsonOf(shots) {
  return `${JSON.stringify(
    shots.map((shot) => shot.entry),
    null,
    2
  )}
`;
}
function staleShotsOf(existing, shots) {
  const kept = new Set(shots.map((shot) => shot.file));
  return existing.filter((file) => SHOT_FILE.test(file) && !kept.has(file)).sort();
}
var SHOOT_ORIGIN = "http://tc-design.invalid";
var RENDER_TIMEOUT_MS = 3e4;
var INLINE_SCRIPT = /<script\b[^>]*>([\s\S]*?)<\/script\s*>/gi;
function rendererPolicyOfPage(html) {
  const scripts = [...html.matchAll(INLINE_SCRIPT)];
  if (scripts.length !== 1 || /<script\b[^>]*\bsrc=/i.test(html)) {
    throw new Error("the renderer page must carry exactly one inline script and no script file");
  }
  return designRendererPolicyOf(scriptHashOf(scripts[0]?.[1] ?? ""));
}
function hostPolicyOf(hostHtml) {
  const script = [...hostHtml.matchAll(INLINE_SCRIPT)][0]?.[1] ?? "";
  return [
    "default-src 'none'",
    `script-src ${scriptHashOf(script)}`,
    "style-src 'unsafe-inline'",
    `frame-src ${SHOOT_ORIGIN}${DESIGN_RENDERER_PATH}`,
    "connect-src 'none'",
    "img-src 'none'",
    "font-src 'none'",
    "worker-src 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'none'"
  ].join("; ");
}
var NO_WEBRTC_SCRIPT = `for (const name of ['RTCPeerConnection', 'webkitRTCPeerConnection', 'RTCDataChannel', 'RTCSessionDescription', 'RTCIceCandidate', 'WebTransport']) { try { delete globalThis[name]; } catch {} }`;
var SHOOT_LAUNCH_ARGS = [
  "--force-webrtc-ip-handling-policy",
  "--webrtc-ip-handling-policy=disable_non_proxied_udp",
  // A proxy that answers nothing: the routes fulfil or abort every request first, so only traffic that slips past
  // them (a WebRTC relay over TCP) would ever reach it, and it goes nowhere.
  "--proxy-server=http://127.0.0.1:9",
  "--proxy-bypass-list=<-loopback>"
];
function hostPageOf(size) {
  return `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;overflow:hidden;background:transparent}iframe{border:0;display:block}</style></head><body><iframe id="renderer" title="design" sandbox="allow-scripts" referrerpolicy="no-referrer" width="${String(size.w)}" height="${String(size.h)}" src="/design-renderer/"></iframe><script>
window.__tc = { ready: false, answers: {} };
const frame = document.getElementById('renderer');
window.addEventListener('message', (event) => {
  if (event.source !== frame.contentWindow || typeof event.data !== 'object' || event.data === null) return;
  if (event.data.kind === 'tc-design:ready') window.__tc.ready = true;
  if (event.data.kind === 'tc-design:rendered' || event.data.kind === 'tc-design:failed') window.__tc.answers[event.data.seq] = event.data;
});
window.__tcRender = (message) => frame.contentWindow.postMessage(message, '*');
</script></body></html>`;
}
var POLL_MS = 25;
async function waitUntil(page, expression, what) {
  const deadline = Date.now() + RENDER_TIMEOUT_MS;
  while (await page.evaluate(expression) !== true) {
    if (Date.now() > deadline)
      throw new Error(`timed out after ${String(RENDER_TIMEOUT_MS)} ms waiting for ${what}`);
    await new Promise((done) => setTimeout(done, POLL_MS));
  }
}
function securityHeadersOf(policy) {
  return { "content-security-policy": policy, "referrer-policy": "no-referrer" };
}
async function fontsReady(page) {
  const main = page.mainFrame();
  const frame = page.frames().find((candidate) => candidate.parentFrame() === main);
  if (frame === void 0) throw new Error("the renderer frame is gone");
  let timer;
  const timeout = new Promise((_, fail2) => {
    timer = setTimeout(() => {
      fail2(new Error(`timed out after ${String(RENDER_TIMEOUT_MS)} ms waiting for the renderer's fonts`));
    }, RENDER_TIMEOUT_MS);
  });
  try {
    await Promise.race([
      frame.evaluate(
        "document.fonts.ready.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => done(document.fonts.status)))))"
      ),
      timeout
    ]);
  } finally {
    clearTimeout(timer);
  }
}
async function playwrightRenderer(chromium, rendererHtml, lang) {
  const rendererPolicy = rendererPolicyOfPage(rendererHtml);
  const browser = await chromium.launch({ headless: true, args: SHOOT_LAUNCH_ARGS });
  let seq = 0;
  return {
    async render(doc, shot) {
      const { w, h } = shot.size;
      const context = await browser.newContext({
        viewport: { width: w, height: h },
        deviceScaleFactor: 2,
        reducedMotion: "reduce",
        javaScriptEnabled: true
      });
      try {
        const hostHtml = hostPageOf(shot.size);
        const hostPolicy = hostPolicyOf(hostHtml);
        await context.route("**/*", async (route) => {
          const url = new URL(route.request().url());
          if (url.origin !== SHOOT_ORIGIN) return route.abort();
          if (url.pathname === "/") {
            return route.fulfill({
              status: 200,
              contentType: "text/html",
              body: hostHtml,
              headers: securityHeadersOf(hostPolicy)
            });
          }
          if (url.pathname === DESIGN_RENDERER_PATH) {
            return route.fulfill({
              status: 200,
              contentType: "text/html",
              body: rendererHtml,
              headers: securityHeadersOf(rendererPolicy)
            });
          }
          return route.abort();
        });
        await context.routeWebSocket(
          /.*/,
          async (ws) => ws.close({ code: 1008, reason: "no network while shooting" })
        );
        await context.addInitScript({ content: NO_WEBRTC_SCRIPT });
        const page = await context.newPage();
        await page.goto(`${SHOOT_ORIGIN}/`);
        await waitUntil(page, "window.__tc.ready === true", "the renderer page to be ready");
        seq += 1;
        const message = {
          kind: "tc-design:render",
          v: DESIGN_PROTOCOL_VERSION,
          seq,
          doc,
          frameId: shot.frameId,
          theme: shot.theme,
          motion: "reduce",
          lang,
          mode: "view"
        };
        await page.evaluate(`window.__tcRender(${JSON.stringify(message)})`);
        await waitUntil(page, `window.__tc.answers[${String(seq)}] !== undefined`, "the renderer to answer");
        const answer = await page.evaluate(`window.__tc.answers[${String(seq)}]`);
        if (answer.kind !== "tc-design:rendered") {
          throw new Error(
            `the renderer could not draw ${shot.frameId} (${shot.theme}): ${answer.reason ?? "failed"}${answer.value ? ` \u201C${answer.value}\u201D` : ""}${answer.detail ? `: ${answer.detail}` : ""}`
          );
        }
        await fontsReady(page);
        return await page.screenshot({ type: "png" });
      } finally {
        await context.close();
      }
    },
    async close() {
      await browser.close();
    }
  };
}

// tools/tc-design/src/cli.ts
var USAGE = [
  "usage: tc-design check <design.json | glob>...",
  "       tc-design apply <design.json> <revision.json>",
  "       tc-design shoot <design.json> --renderer <renderer.html> [--lang <lang>]",
  "       tc-design registry"
].join("\n");
var REVISION_MAX_BYTES = 512 * 1024;
var RENDERER_MAX_BYTES = 8 * 1024 * 1024;
var UsageError = class extends Error {
};
function isMissing(error) {
  return error instanceof Error && "code" in error && (error.code === "ENOENT" || error.code === "ENOTDIR");
}
function readBounded(cwd, file, max, what) {
  const path = resolve2(cwd, file);
  let size;
  try {
    size = statSync2(path).size;
  } catch (error) {
    if (isMissing(error)) throw new UsageError(`tc-design: no such file: ${file}`);
    throw error;
  }
  if (size > max) {
    throw new UsageError(`tc-design: ${what} ${file} is ${String(size)} bytes, over ${String(max)}`);
  }
  return readFileSync2(path, "utf8");
}
function reasonText(reason) {
  return `${reason.code}${reason.path === "" ? "" : ` at ${reason.path}`}: ${reason.detail}`;
}
async function runCli(args, io) {
  const [command, ...rest] = args;
  try {
    switch (command) {
      case "check":
        return check(rest, io);
      case "apply":
        return apply(rest, io);
      case "shoot":
        return await shoot(rest, io);
      case "registry":
        if (rest.length > 0) throw new UsageError(USAGE);
        io.out(registryText());
        return 0;
      default:
        throw new UsageError(USAGE);
    }
  } catch (error) {
    if (error instanceof UsageError) {
      io.err(error.message);
      return 2;
    }
    throw error;
  }
}
function registryText() {
  const components = Object.fromEntries(
    Object.entries(DESIGN_COMPONENTS).map(([name, spec]) => [
      name,
      { source: spec.source, acceptsChildren: spec.acceptsChildren, slots: spec.slots, props: spec.props }
    ])
  );
  return JSON.stringify(
    {
      schema: DESIGN_DOC_SCHEMA,
      devices: DESIGN_DEVICE_SIZE,
      tokens: DESIGN_TOKENS,
      icons: DESIGN_ICONS,
      components
    },
    null,
    2
  );
}
function check(patterns, io) {
  if (patterns.length === 0) throw new UsageError(USAGE);
  const { files, missing } = filesOf(patterns, io.cwd);
  for (const path of missing) io.err(`tc-design: no such file: ${path}`);
  if (missing.length > 0) return 2;
  let invalid = 0;
  for (const file of files) {
    const result = checkFile(file, io.cwd);
    if (result.ok) {
      io.out(`ok    ${file}`);
    } else {
      invalid += 1;
      io.out(`FAIL  ${file}: ${reasonText(result.reason)}`);
    }
  }
  io.out(
    files.length === 0 ? "tc-design: no design documents matched" : `tc-design: ${files.length - invalid} valid, ${invalid} invalid`
  );
  return invalid === 0 ? 0 : 1;
}
function apply(args, io) {
  if (args.length !== 2) throw new UsageError(USAGE);
  const [designFile, revisionFile] = args;
  const escape = roundEscapeOf(io.cwd, designFile);
  if (escape !== null) {
    io.out(`FAIL  ${designFile}: ${escape}`);
    return 1;
  }
  const docText = readBounded(io.cwd, designFile, DESIGN_DOC_MAX_BYTES, "design");
  const revisionText = readBounded(io.cwd, revisionFile, REVISION_MAX_BYTES, "revision");
  const result = applyRevision(docText, revisionText);
  if (!result.ok) {
    io.out(`FAIL  ${designFile}: ${result.detail}`);
    return 1;
  }
  if (result.applied.length > 0) {
    const path = resolve2(io.cwd, designFile);
    writeOwnFile(realpathSync(dirname(path)), basename(path), designFileTextOf(result.doc));
  }
  for (const line of result.applied) {
    io.out(`applied      ops[${String(line.index)}] ${JSON.stringify(line.words)}`);
  }
  for (const line of result.failed) {
    io.out(`not-applied  ops[${String(line.index)}] ${JSON.stringify(line.words)}`);
  }
  for (const comment of result.comments) {
    io.out(`comment      ${comment.id} on ${comment.target} ${JSON.stringify(comment.text)}`);
  }
  if (result.note !== null) io.out(`note         ${JSON.stringify(result.note)}`);
  io.out(
    `tc-design: ${String(result.applied.length)} applied, ${String(result.failed.length)} not applied, ${String(result.comments.length)} comments`
  );
  return result.failed.length === 0 ? 0 : 3;
}
function shootArgsOf(args) {
  let design;
  let renderer;
  let lang = "ru";
  for (let i = 0; i < args.length; i += 1) {
    const arg = args[i] ?? "";
    if (arg === "--renderer" || arg === "--lang") {
      const value = args[i + 1];
      if (value === void 0) throw new UsageError(USAGE);
      if (arg === "--renderer") renderer = value;
      else lang = value;
      i += 1;
    } else if (design === void 0 && !arg.startsWith("--")) {
      design = arg;
    } else {
      throw new UsageError(USAGE);
    }
  }
  if (design === void 0 || renderer === void 0) throw new UsageError(USAGE);
  if (!DESIGN_LANGS.includes(lang)) {
    throw new UsageError(`tc-design: --lang must be one of ${DESIGN_LANGS.join(", ")}`);
  }
  return { design, renderer, lang };
}
async function shoot(args, io) {
  const options = shootArgsOf(args);
  const escape = roundEscapeOf(io.cwd, options.design);
  if (escape !== null) {
    io.out(`FAIL  ${options.design}: ${escape}`);
    return 1;
  }
  const parsed = parseDesignDoc(readBounded(io.cwd, options.design, DESIGN_DOC_MAX_BYTES, "design"));
  if (!parsed.ok) {
    io.out(`FAIL  ${options.design}: ${reasonText(parsed.reason)}`);
    return 1;
  }
  const shots = shotsOf(parsed.doc);
  if (shots.length > SHOTS_MAX) {
    io.out(
      `FAIL  ${options.design}: ${String(shots.length)} screenshots, over ${String(SHOTS_MAX)}: the board lists at most 40 files per issue; give frames one theme or split the round`
    );
    return 1;
  }
  const rendererHtml = readBounded(io.cwd, options.renderer, RENDERER_MAX_BYTES, "renderer page");
  const folder = realpathSync(dirname(resolve2(io.cwd, options.design)));
  const targets = [...shots.map((shot) => shot.file), SCREENS_FILE];
  const unsafe = targets.filter((name) => !isPlainOrAbsent(join(folder, name)));
  if (unsafe.length > 0) {
    io.out(
      `FAIL  ${options.design}: ${unsafe.join(", ")} ${unsafe.length === 1 ? "is" : "are"} not a plain file of the round (a link, a hard link or a folder); shoot never writes through one`
    );
    return 1;
  }
  const renderer = await (io.renderer ?? defaultRenderer(io.cwd))(rendererHtml, options.lang);
  try {
    for (const shot of shots) {
      writeOwnFile(folder, shot.file, await renderer.render(parsed.doc, shot));
      io.out(`shot  ${shot.file}`);
    }
  } finally {
    await renderer.close();
  }
  for (const file of staleShotsOf(readdirSync(folder), shots)) {
    const info = lstatSync(join(folder, file));
    if (!info.isFile() && !info.isSymbolicLink()) continue;
    rmSync(join(folder, file));
    io.out(`gone  ${file}`);
  }
  writeOwnFile(folder, SCREENS_FILE, screensJsonOf(shots));
  io.out(`tc-design: ${String(shots.length)} screenshots and screens.json`);
  return 0;
}
var SCREENS_FILE = "screens.json";
function roundEscapeOf(cwd, designFile) {
  const path = resolve2(cwd, designFile);
  if (!isPlainOrAbsent(path))
    return "not a plain file (a link, a hard link or a folder); never read or written through";
  if (!existsSync(path)) return null;
  const outside = "its folder is reached through a link (a linked round or design folder); refused";
  let inRepository = false;
  let linkBelow = false;
  for (let dir = dirname(path); ; dir = dirname(dir)) {
    const isRoot = dirname(dir) === dir;
    if (!isRoot && existsSync(join(dir, ".git"))) {
      if (linkBelow) return outside;
      inRepository = true;
    }
    linkBelow ||= lstatSync(dir).isSymbolicLink();
    if (isRoot) break;
  }
  if (inRepository) return null;
  const below = (folder, root) => folder === root || folder.startsWith(`${root}${sep}`);
  return below(realpathSync(dirname(path)), realpathSync(cwd)) ? null : outside;
}
function isPlainOrAbsent(path) {
  try {
    const info = lstatSync(path);
    return info.isFile() && info.nlink === 1;
  } catch (error) {
    if (error instanceof Error && "code" in error && error.code === "ENOENT") return true;
    throw error;
  }
}
function writeOwnFile(folder, name, data) {
  const path = join(folder, name);
  if (!isPlainOrAbsent(path)) throw new Error(`tc-design: ${name} is not a plain file of the round`);
  const fd = openSync(
    path,
    constants.O_WRONLY | constants.O_CREAT | constants.O_TRUNC | constants.O_NOFOLLOW,
    420
  );
  try {
    const bytes = typeof data === "string" ? Buffer.from(data, "utf8") : data;
    for (let done = 0; done < bytes.length; ) done += writeSync(fd, bytes, done);
  } finally {
    closeSync(fd);
  }
}
function defaultRenderer(cwd) {
  return async (html, lang) => {
    const require2 = createRequire(join(cwd, "package.json"));
    let entry;
    try {
      entry = require2.resolve("playwright");
    } catch (error) {
      if (error instanceof Error && "code" in error && error.code === "MODULE_NOT_FOUND") {
        throw new UsageError(
          "tc-design: shoot needs Playwright in this repository (npm i -D playwright; npx playwright install chromium)"
        );
      }
      throw error;
    }
    const loaded = await import(pathToFileURL(entry).href);
    const chromium = loaded.chromium ?? loaded.default?.chromium;
    if (chromium === void 0) throw new UsageError("tc-design: this Playwright has no chromium");
    return playwrightRenderer(chromium, html, lang);
  };
}

// tools/tc-design/src/main.ts
process.exitCode = await runCli(process.argv.slice(2), {
  cwd: process.cwd(),
  out: (line) => process.stdout.write(`${line}
`),
  err: (line) => process.stderr.write(`${line}
`)
});
