"use strict";

// TuftLoco static demo: a Spotify remote for the Pimoroni Tufty 2350.
// Everything runs in this page. "Live" mode talks to a mock Spotify (below)
// with latency and injectable faults; "Simulator" mode never sends commands.
// Behaviour follows PicoLoco's requirements (FR-1..FR-13), adapted from a
// touch console to the Tufty's 320x240 screen and its A/B/C/Up/Down buttons.

(() => {
  const POLL_MS = 2500;
  const POLL_SOON_MS = 500;
  const BACKOFF_MAX_MS = 30000;
  const HOLD_MS = 550;
  const REPEAT_DELAY_MS = 380;
  const REPEAT_MS = 110;
  const VOL_THROTTLE_MS = 120;
  const STILL_WAITING_MS = 3000;
  const CONFIRM_MS = 10000;
  const TOAST_MS = 2100;
  const THEME_KEY = "tuftloco-theme";
  const LEDS_KEY = "tuftloco-leds";

  const $ = (id) => document.getElementById(id);
  const now = () => performance.now();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const esc = (s) =>
    String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const fmt = (ms) => {
    const s = Math.max(0, Math.floor(ms / 1000));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  };
  const clone = (o) => JSON.parse(JSON.stringify(o));

  // ---------------------------------------------------------------- data

  const TRACKS = [
    { id: "t1", title: "Pneuma", artist: "Tool", duration: 713000 },
    { id: "t2", title: "Teardrop", artist: "Massive Attack", duration: 329000 },
    { id: "t3", title: "Strobe", artist: "deadmau5", duration: 637000 },
    { id: "t4", title: "Innerbloom", artist: "RÜFÜS DU SOL", duration: 578000 },
    { id: "t5", title: "Midnight City", artist: "M83", duration: 243000 },
    { id: "t6", title: "Windowlicker", artist: "Aphex Twin", duration: 367000 },
  ];

  const DEVICE_SEED = [
    { id: "bo", name: "Bang & Olufsen Speakers", type: "Speaker", volume: 74, supportsVolume: true, restricted: false },
    { id: "mbp", name: "MacBook Pro M4", type: "Computer", volume: 55, supportsVolume: true, restricted: false },
    { id: "sonos", name: "Living Room Sonos", type: "Speaker", volume: 40, supportsVolume: true, restricted: false },
    { id: "pixel", name: "Eleni's Pixel 9", type: "Smartphone", volume: 80, supportsVolume: true, restricted: false },
    { id: "tv", name: "Bedroom TV", type: "TV", volume: null, supportsVolume: false, restricted: false },
    { id: "kitchen", name: "Kitchen Speaker", type: "Speaker", volume: 30, supportsVolume: true, restricted: true },
  ];

  const ICONS = {
    Speaker: '<svg viewBox="0 0 16 16"><rect x="3.5" y="1.5" width="9" height="13" rx="2"/><circle cx="8" cy="9.5" r="2.5"/><circle cx="8" cy="4.6" r="0.8"/></svg>',
    Computer: '<svg viewBox="0 0 16 16"><rect x="2.5" y="3" width="11" height="7.5" rx="1"/><path d="M1 13h14"/></svg>',
    Smartphone: '<svg viewBox="0 0 16 16"><rect x="4.5" y="1.5" width="7" height="13" rx="1.5"/><path d="M7 12.5h2"/></svg>',
    TV: '<svg viewBox="0 0 16 16"><rect x="1.5" y="3" width="13" height="8.5" rx="1"/><path d="M5 14h6"/></svg>',
    None: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/><path d="M4 12 12 4"/></svg>',
    Lock: '<svg viewBox="0 0 16 16"><rect x="3.5" y="7" width="9" height="7" rx="1.5"/><path d="M5.5 7V5a2.5 2.5 0 0 1 5 0v2"/></svg>',
    Leds: '<svg viewBox="0 0 16 16"><path d="M6 11.5V10A4.5 4.5 0 1 1 10 10v1.5z"/><path d="M6.5 14h3"/></svg>',
    Menu: '<svg viewBox="0 0 16 16"><path d="M3 4h10M3 8h10M3 12h10"/></svg>',
    Theme: '<svg viewBox="0 0 16 16"><path d="M13 9.5A5.5 5.5 0 1 1 6.5 3a4.5 4.5 0 0 0 6.5 6.5z"/></svg>',
    Diag: '<svg viewBox="0 0 16 16"><path d="M1 8h3l2-5 4 10 2-5h3"/></svg>',
    Coffee: '<svg viewBox="0 0 16 16"><path d="M2.5 6.5h9v3a4 4 0 0 1-4 4h-1a4 4 0 0 1-4-4z"/><path d="M11.5 7.5h1a2 2 0 0 1 0 4h-1.2M5 1.5v2.5M8 1.5v2.5"/></svg>',
  };
  const deviceIcon = (type) => ICONS[type] || ICONS.Speaker;

  const COFFEE_URL = "https://buymeacoffee.com/georgiosnikitas";
  // QR code (version 3, ECC M) of COFFEE_URL, one 29-bit row per hex word, made with node-qrcode.
  // Regenerate it if the URL changes.
  const COFFEE_QR =
    "1fcd9f7f 104e3941 175d425d 175cc85d 17575f5d 105b7041 1fd5557f 001a2300 17c7ce7c 098f1ef1 " +
    "0ce02930 1618512a 12c6c80c 13af57f1 1ed2b9bc 1ca84102 0c59382c 123497f5 17d2f0b4 16179372 " +
    "174849f7 00141d1f 1fc03b5c 105c6312 175109f7 1753512f 17537efe 1048954a 1fdf2a54";
  function qrSvg(hexRows) {
    const rows = hexRows.split(" ").map((h) => parseInt(h, 16));
    const n = rows.length;
    let d = "";
    rows.forEach((bits, y) => {
      for (let x = 0; x < n; ) {
        if (!((bits >>> (n - 1 - x)) & 1)) {
          x++;
          continue;
        }
        let w = 0;
        while (x + w < n && (bits >>> (n - 1 - x - w)) & 1) w++;
        d += `M${x} ${y}h${w}v1h-${w}z`;
        x += w;
      }
    });
    const q = 2; // quiet zone, in modules; the white card adds the rest
    return `<svg viewBox="${-q} ${-q} ${n + 2 * q} ${n + 2 * q}" shape-rendering="crispEdges"><rect x="${-q}" y="${-q}" width="${n + 2 * q}" height="${n + 2 * q}" fill="#fff"/><path d="${d}" fill="#000"/></svg>`;
  }

  // The Buy Me a Coffee cup, from buymeacoffee.com's button logo (viewBox 0 0 35 50) without its sub-pixel specks.
  const BMC_COFFEE =
    "M18.4 23.1C16.6 23.9 14.6 24.7 11.9 24.7C10.8 24.7 9.7 24.6 8.7 24.3L10.5 43C10.6 43.8 10.9 44.5 11.5 45.1C12.1 45.6 12.8 45.9 13.6 45.9" +
    "C13.6 45.9 16.2 46 17 46C18 46 20.7 45.9 20.7 45.9C21.5 45.9 22.3 45.6 22.8 45.1C23.4 44.5 23.8 43.8 23.8 43L25.8 22.3C24.9 22 24 21.8 23.1 21.8" +
    "C21.3 21.8 20 22.4 18.4 23.1Z";
  const BMC_CUP =
    "M34.2 13.4L33.9 12C33.7 10.7 33.1 9.6 31.8 9.1C31.4 9 31 8.9 30.7 8.6C30.3 8.3 30.2 7.8 30.2 7.4C30.1 6.6 29.9 5.8 29.8 5C29.7 4.4 29.6 3.6 29.3 3" +
    "C28.9 2.2 28 1.7 27.2 1.4C26.8 1.2 26.3 1.1 25.9 .9C23.8 .4 21.7 .2 19.5 .1C17 -.1 14.4 -0 11.9 .2C10 .4 8 .6 6.2 1.2C5.5 1.5 4.8 1.8 4.3 2.3" +
    "C3.7 2.9 3.5 3.9 4 4.7C4.3 5.2 4.8 5.6 5.4 5.9C6.1 6.2 6.9 6.5 7.7 6.7C9.9 7.1 12.3 7.3 14.5 7.4C17.1 7.5 19.6 7.4 22.1 7.2C22.7 7.1 23.3 7 23.9 6.9" +
    "C24.7 6.8 25.1 5.9 24.9 5.2C24.7 4.4 24 4.1 23.2 4.2C23.1 4.2 23 4.2 22.9 4.2L22.8 4.3C22.5 4.3 22.2 4.3 22 4.4C21.4 4.4 20.9 4.5 20.3 4.5" +
    "C19.1 4.6 17.9 4.6 16.6 4.6C15.4 4.6 14.2 4.6 13 4.5C12.5 4.5 11.9 4.4 11.4 4.4C11.1 4.3 10.9 4.3 10.6 4.3L10.4 4.3L10.3 4.3L10.1 4.2" +
    "C9.6 4.2 9.1 4.1 8.6 4C8.5 3.9 8.5 3.9 8.5 3.9C8.4 3.8 8.4 3.8 8.4 3.7C8.4 3.7 8.4 3.6 8.5 3.6C8.5 3.5 8.5 3.5 8.6 3.5H8.6C9 3.4 9.5 3.3 9.9 3.3" +
    "C10 3.2 10.2 3.2 10.3 3.2H10.3C10.6 3.2 10.9 3.1 11.2 3.1C13.5 2.9 15.9 2.8 18.2 2.9C19.4 2.9 20.6 3 21.7 3.1C21.9 3.1 22.2 3.1 22.4 3.1" +
    "C22.5 3.2 22.6 3.2 22.7 3.2L22.9 3.2C23.4 3.3 24 3.4 24.6 3.5C25.4 3.7 26.4 3.8 26.8 4.7C26.9 4.9 26.9 5.2 27 5.5L27.1 5.9C27.1 5.9 27.1 5.9 27.1 6" +
    "C27.3 6.8 27.5 7.7 27.7 8.6C27.7 8.7 27.7 8.8 27.7 8.8C27.6 8.9 27.6 9 27.6 9C27.5 9.1 27.5 9.1 27.4 9.2C27.4 9.2 27.3 9.2 27.2 9.2H27.2L27.1 9.2" +
    "L27 9.3C26.6 9.3 26.3 9.3 25.9 9.4C25.2 9.5 24.5 9.6 23.7 9.6C22.3 9.7 20.8 9.8 19.4 9.8C18.7 9.9 17.9 9.9 17.2 9.9C14.2 9.9 11.3 9.7 8.4 9.4" +
    "C8.1 9.3 7.8 9.3 7.5 9.2C7.7 9.3 7.3 9.2 7.2 9.2C7 9.2 6.8 9.2 6.6 9.1C5.9 9 5.2 8.9 4.6 8.8C3.8 8.7 3 8.7 2.2 9.1C1.6 9.4 1.1 10 .8 10.6" +
    "C.5 11.2 .4 12 .3 12.7C.1 13.4 -.1 14.1 0 14.9C.2 16.4 1.3 17.7 2.9 18C4.3 18.3 5.8 18.5 7.3 18.7C13.2 19.4 19.1 19.5 24.9 18.9" +
    "C25.4 18.9 25.9 18.8 26.4 18.8C26.5 18.8 26.6 18.8 26.8 18.8C26.9 18.9 27.1 19 27.2 19.1C27.3 19.2 27.4 19.3 27.4 19.4C27.4 19.6 27.5 19.7 27.5 19.9" +
    "L27.3 21.3C27 24.3 26.7 27.2 26.4 30.1C26.1 33.2 25.8 36.3 25.5 39.4C25.4 40.2 25.3 41.1 25.2 42C25.1 42.8 25.1 43.7 24.9 44.5" +
    "C24.7 45.9 23.8 46.7 22.5 47C21.3 47.3 20.1 47.4 18.9 47.4C17.5 47.4 16.1 47.4 14.8 47.4C13.3 47.4 11.6 47.2 10.4 46.2C9.5 45.2 9.3 43.7 9.2 42.4" +
    "C9 40.7 8.8 39 8.7 37.3L7.7 27.8L7 21.7C7 21.6 7 21.5 7 21.4C6.9 20.6 6.4 19.9 5.6 20C4.9 20 4.1 20.6 4.2 21.4L4.7 25.9L5.7 35.3" +
    "C5.9 38 6.2 40.7 6.5 43.4C6.5 43.9 6.6 44.4 6.6 44.9C6.9 47.7 9.1 49.2 11.7 49.6C13.2 49.9 14.8 49.9 16.4 50C18.4 50 20.4 50.1 22.4 49.7" +
    "C25.3 49.2 27.5 47.2 27.8 44.2C27.9 43.3 28 42.4 28.1 41.5C28.4 38.6 28.6 35.7 28.9 32.8L29.9 23.4L30.4 19C30.4 18.8 30.5 18.6 30.6 18.4" +
    "C30.8 18.3 30.9 18.2 31.2 18.1C32 17.9 32.8 17.7 33.4 17C34.3 16 34.5 14.7 34.2 13.4ZM2.8 14.3C2.8 14.3 2.8 14.4 2.8 14.4C2.8 14.4 2.8 14.3 2.8 14.3Z" +
    "M2.9 14.9C2.9 14.9 2.9 14.9 2.9 15C2.9 14.9 2.9 14.9 2.9 14.9H2.9ZM3 15C3 15.1 3 15.1 3 15V15ZM3.1 15.2H3.1C3.1 15.2 3.1 15.2 3.1 15.2" +
    "C3.1 15.2 3.1 15.2 3.1 15.2H3.1ZM31.1 15C30.8 15.2 30.4 15.4 29.9 15.4C24.9 16.2 19.9 16.6 14.8 16.4C11.2 16.3 7.6 15.9 4 15.4C3.6 15.3 3.3 15.3 3 15" +
    "C2.6 14.5 2.8 13.5 2.9 12.9C3 12.4 3.2 11.7 3.9 11.6C4.9 11.5 6 11.9 7 12C8.2 12.2 9.4 12.4 10.6 12.5C15.8 12.9 21 12.9 26.1 12.2" +
    "C27.1 12.1 28 11.9 28.9 11.8C29.7 11.6 30.6 11.3 31.1 12.2C31.5 12.8 31.5 13.6 31.5 14.2C31.5 14.5 31.3 14.8 31.1 15H31.1Z";
  const bmcLogo = (cls) =>
    `<svg class="${cls}" viewBox="0 0 35 50" aria-hidden="true"><path class="bmc-coffee" d="${BMC_COFFEE}"/><path class="bmc-cup" d="${BMC_CUP}"/></svg>`;

  const GLYPH = {
    prev: '<svg viewBox="0 0 10 10"><path d="M1 1h1.6v8H1zM9 1v8L3 5z"/></svg>',
    next: '<svg viewBox="0 0 10 10"><path d="M7.4 1H9v8H7.4zM1 1v8l6-4z"/></svg>',
    play: '<svg viewBox="0 0 10 10"><path d="M2 1v8l7-4z"/></svg>',
    pause: '<svg viewBox="0 0 10 10"><path d="M2 1h2.2v8H2zM5.8 1H8v8H5.8z"/></svg>',
  };

  // Generated covers: the four designs from PicoLoco's web/cover.mjs (MIT),
  // picked by an FNV-1a hash of title and artist and drawn in the theme palette.
  const PALETTES = {
    macchiato: { crust: "#181926", base: "#24273a", mauve: "#c6a0f6", pink: "#f5bde6", lavender: "#b7bdf8", peach: "#f5a97f", red: "#ed8796", teal: "#8bd5ca", sky: "#91d7e3", blue: "#8aadf4", gold: "#eed49f" },
    latte: { crust: "#dce0e8", base: "#eff1f5", mauve: "#8839ef", pink: "#ea76cb", lavender: "#7287fd", peach: "#fe640b", red: "#d20f39", teal: "#179299", sky: "#04a5e5", blue: "#1e66f5", gold: "#4c4f69" },
  };
  const DESIGNS = [
    { accent: "mauve", layers: (p) => `<circle cx="125" cy="125" r="88" fill="none" stroke="${p.mauve}" stroke-width="1.8" stroke-opacity="0.85"/><circle cx="125" cy="125" r="68" fill="none" stroke="${p.pink}" stroke-width="1.2" stroke-dasharray="3 4"/><polygon points="125,36 198,182 44,88 206,88 52,182" fill="none" stroke="${p.mauve}" stroke-width="2.1"/><polygon points="125,214 198,68 44,162 206,162 52,68" fill="none" stroke="${p.lavender}" stroke-width="1.3" stroke-opacity="0.8"/><circle cx="125" cy="125" r="14" fill="${p.base}" stroke="${p.mauve}" stroke-width="1.8"/><circle cx="125" cy="125" r="4.5" fill="${p.mauve}"/>` },
    { accent: "peach", layers: (p) => `<circle cx="125" cy="125" r="84" fill="none" stroke="${p.peach}" stroke-width="2.1"/><circle cx="125" cy="125" r="60" fill="none" stroke="${p.red}" stroke-width="1.4" stroke-dasharray="8 4"/><path d="M102 52 V116 C102 135 148 135 148 116 V52" fill="none" stroke="${p.gold}" stroke-width="8.5" stroke-linecap="round"/><line x1="125" y1="131" x2="125" y2="200" stroke="${p.gold}" stroke-width="8.5" stroke-linecap="round"/><path d="M86 66 Q 74 90 86 114 M164 66 Q 176 90 164 114" fill="none" stroke="${p.peach}" stroke-width="2"/>` },
    { accent: "teal", layers: (p) => `<circle cx="182" cy="56" r="14" fill="${p.red}" fill-opacity="0.92"/><polygon points="12,186 68,76 118,150 162,58 236,186" fill="${p.sky}" fill-opacity="0.24" stroke="${p.teal}" stroke-width="2"/><polygon points="38,196 96,106 144,164 192,96 242,196" fill="${p.crust}" fill-opacity="0.72" stroke="${p.sky}" stroke-width="1.5"/><line x1="12" y1="186" x2="238" y2="186" stroke="${p.teal}" stroke-width="1.8"/>` },
    { accent: "blue", layers: (p) => `<circle cx="125" cy="125" r="88" fill="none" stroke="${p.blue}" stroke-width="1.3" stroke-opacity="0.55"/><circle cx="125" cy="125" r="64" fill="none" stroke="${p.teal}" stroke-width="1.8"/><path d="M18 125 Q 55 38, 90 125 T 160 125 T 232 125" fill="none" stroke="${p.teal}" stroke-width="2.5"/><path d="M18 125 Q 55 212, 90 125 T 160 125 T 232 125" fill="none" stroke="${p.mauve}" stroke-width="2.1"/>` },
  ];
  const encoder = new TextEncoder();
  function fnv1a32(text) {
    let h = 0x811c9dc5;
    for (const b of encoder.encode(text)) {
      h ^= b;
      h = Math.imul(h, 0x01000193) >>> 0;
    }
    return h >>> 0;
  }
  function coverFor(item, theme) {
    const key = item ? `${item.name}\u0000${item.artists}` : "";
    const d = DESIGNS[fnv1a32(key) % DESIGNS.length];
    const p = PALETTES[theme];
    const svg = `<svg viewBox="0 0 250 250" xmlns="http://www.w3.org/2000/svg"><defs><radialGradient id="bg" cx="50%" cy="48%" r="70%"><stop offset="0%" stop-color="${p[d.accent]}" stop-opacity="0.28"/><stop offset="55%" stop-color="${p.base}"/><stop offset="100%" stop-color="${p.crust}"/></radialGradient></defs><rect width="250" height="250" fill="url(#bg)"/>${d.layers(p)}</svg>`;
    const hex = p[d.accent];
    return {
      uri: `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`,
      rgb: [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)).join(", "),
    };
  }

  // ---------------------------------------------------------- mock Spotify

  function newWorld() {
    return { devices: clone(DEVICE_SEED), activeId: "bo", track: 0, playing: true, progress: 168000, idle: false, at: now() };
  }

  function advance(w) {
    const t = now();
    if (w.playing && !w.idle && w.activeId) {
      w.progress += t - w.at;
      while (w.progress >= TRACKS[w.track].duration) {
        w.progress -= TRACKS[w.track].duration;
        w.track = (w.track + 1) % TRACKS.length;
      }
    }
    w.at = t;
  }

  const activeOf = (w) => w.devices.find((d) => d.id === w.activeId) || null;

  function deviceJson(d, w) {
    return {
      id: d.id,
      name: d.name,
      type: d.type,
      is_active: d.id === w.activeId,
      is_restricted: d.restricted,
      supports_volume: d.supportsVolume,
      volume_percent: d.supportsVolume ? d.volume : null,
    };
  }

  // Shape of the console API's GET /api/state; the token never leaves the device.
  function snapshotOf(w) {
    advance(w);
    const dev = activeOf(w);
    const t = TRACKS[w.track];
    return {
      device: dev ? deviceJson(dev, w) : null,
      playback:
        dev && !w.idle
          ? { is_playing: w.playing, progress_ms: Math.round(w.progress), item: { id: t.id, name: t.title, artists: t.artist, duration_ms: t.duration } }
          : null,
      devices: w.devices.map((d) => deviceJson(d, w)),
      auth: { access_token: "[redacted]", refresh_token: "[redacted]" },
    };
  }

  function validate(w, cmd, arg) {
    const dev = activeOf(w);
    if (cmd === "transfer") {
      const target = w.devices.find((d) => d.id === arg);
      if (!target) return { status: 404, body: { error: "DEVICE_NOT_FOUND" } };
      if (target.restricted) return { status: 403, body: { error: "RESTRICTED_DEVICE" } };
      return null;
    }
    if (!dev) return { status: 404, body: { error: "NO_ACTIVE_DEVICE" } };
    if (dev.restricted) return { status: 403, body: { error: "RESTRICTED_DEVICE" } };
    if (cmd === "volume" && !dev.supportsVolume) return { status: 403, body: { error: "VOLUME_CONTROL_DISALLOW" } };
    const queued = (w.queued || 0) > 0; // Spotify validates against the state after earlier commands land
    if (cmd === "play" && !queued && w.playing && !w.idle) return { status: 403, body: { error: "ALREADY_IN_STATE", message: "Player command failed: Restriction violated" } };
    if (cmd === "pause" && !queued && (!w.playing || w.idle)) return { status: 403, body: { error: "ALREADY_IN_STATE", message: "Player command failed: Restriction violated" } };
    if ((cmd === "next" || cmd === "previous") && w.idle) return { status: 404, body: { error: "NO_PLAYBACK" } };
    return null;
  }

  function applyCmd(w, cmd, arg) {
    advance(w);
    const dev = activeOf(w);
    switch (cmd) {
      case "play":
        w.idle = false;
        w.playing = true;
        break;
      case "pause":
        w.playing = false;
        break;
      case "next":
        w.track = (w.track + 1) % TRACKS.length;
        w.progress = 0;
        break;
      case "previous":
        if (w.progress > 3000) w.progress = 0;
        else {
          w.track = (w.track - 1 + TRACKS.length) % TRACKS.length;
          w.progress = 0;
        }
        break;
      case "volume":
        if (dev && dev.supportsVolume) dev.volume = arg;
        break;
      case "transfer":
        if (w.devices.some((d) => d.id === arg)) w.activeId = arg;
        break;
    }
  }

  const cloud = { world: newWorld(), fault: "none", latency: 600, rateUntil: 0, log: [] };

  function logRequest(method, path, status, ms) {
    cloud.log.unshift({ method, path, status, ms: Math.round(ms) });
    cloud.log.length = Math.min(cloud.log.length, 40);
    renderLog();
  }

  let postChain = Promise.resolve();
  async function liveApi(method, path, body) {
    const t0 = now();
    const wait = sleep(cloud.latency * (0.6 + Math.random() * 0.8));
    if (method === "POST") {
      // One connection to Spotify: commands arrive in the order they were sent.
      const turn = postChain.then(() => wait);
      postChain = turn.catch(() => {});
      await turn;
    } else await wait;
    const t = now();
    let res;
    if (cloud.fault === "wifi") {
      logRequest(method, path, "—", t - t0);
      throw new Error("timeout");
    }
    if (cloud.fault === "auth") {
      res = { status: 401, body: { error: "reauthorize", message: "Spotify rejected the refresh token (invalid_grant).", refresh_token: "[redacted]" } };
    } else if (cloud.fault === "spotify") {
      res = { status: 502, body: { error: "spotify_unavailable", message: "Spotify did not respond." } };
    } else if (t < cloud.rateUntil) {
      const s = Math.ceil((cloud.rateUntil - t) / 1000);
      res = { status: 429, headers: { "retry-after": s }, body: { error: "rate_limited", retry_after_s: s } };
    } else if (method === "GET") {
      res = { status: 200, body: snapshotOf(cloud.world) };
    } else {
      const cmd = path.split("/").pop();
      const arg = cmd === "volume" ? body.volume_percent : cmd === "transfer" ? body.device_id : undefined;
      const err = validate(cloud.world, cmd, arg);
      if (err) res = err;
      else if (cloud.fault === "reject") res = { status: 502, body: { error: "upstream_rejected", message: "Spotify returned 502 for the command." } };
      else {
        res = { status: 202, body: { accepted: true, command: cmd, ...(body || {}) } };
        if (cloud.fault !== "drop") {
          // Commands land in the order Spotify accepted them.
          const w = cloud.world;
          const at = Math.max(now() + 200 + Math.random() * cloud.latency, (w.lastApplyAt || 0) + 50);
          w.lastApplyAt = at;
          w.queued = (w.queued || 0) + 1;
          setTimeout(() => {
            w.queued--;
            if (cloud.world === w) applyCmd(w, cmd, arg);
          }, at - now());
        }
      }
    }
    logRequest(method, path, res.status, t - t0);
    return res;
  }

  // Simulator mode: a private world, instant answers, never talks to Spotify.
  let simWorld = newWorld();
  async function simApi(method, path, body) {
    await sleep(40);
    if (method === "GET") return { status: 200, body: snapshotOf(simWorld) };
    const cmd = path.split("/").pop();
    const arg = cmd === "volume" ? body.volume_percent : cmd === "transfer" ? body.device_id : undefined;
    const err = validate(simWorld, cmd, arg);
    if (err) return err;
    applyCmd(simWorld, cmd, arg);
    return { status: 202, body: { accepted: true, simulated: true, command: cmd } };
  }

  // -------------------------------------------------------------- UI state

  const loadTheme = () => {
    try {
      return localStorage.getItem(THEME_KEY) === "latte" ? "latte" : "macchiato";
    } catch {
      return "macchiato";
    }
  };
  const loadLeds = () => {
    try {
      return localStorage.getItem(LEDS_KEY) !== "off";
    } catch {
      return true;
    }
  };

  const ui = {
    mode: "live",
    gen: 0,
    stack: ["now"],
    sel: { devices: 0, menu: 0 },
    scroll: { diag: 0 },
    theme: loadTheme(),
    leds: loadLeds(), // the four case lights on the back
    conn: "connecting", // connecting | ok | wifi | spotify | auth | rate
    everOk: false,
    lastErr: null,
    backoff: 0,
    retryAt: 0,
    nextPollAt: 0,
    snap: null,
    snapAt: 0,
    lastStatus: "—",
    lastPayload: "(none yet)",
    lastTrackId: null,
    transport: null,
    vol: { target: null, holding: false, pending: null, timer: 0, lastSent: null },
    lastNonZero: null,
    transfer: null,
    failNote: "",
    toast: null,
  };

  const screen = () => ui.stack[ui.stack.length - 1];

  // The Tufty's own hardware: read locally (network interface, battery ADC, RTC), never from Spotify.
  const tufty = { rssi: -58, battery: 78, usb: false };
  const wifiUp = () => !(ui.mode === "live" && cloud.fault === "wifi"); // the Simulator ignores lab faults
  function wifiLevel() {
    const r = tufty.rssi;
    return r >= -60 ? 3 : r >= -70 ? 2 : r >= -80 ? 1 : 0;
  }
  const WIFI_WORDS = ["Weak", "Fair", "Good", "Excellent"];
  const api = (method, path, body) => (ui.mode === "live" ? liveApi(method, path, body) : simApi(method, path, body));

  function record(res) {
    ui.lastStatus = String(res.status);
    const payload = res.headers ? { status: res.status, headers: res.headers, body: res.body } : { status: res.status, body: res.body };
    ui.lastPayload = JSON.stringify(payload, null, 1);
  }

  function toast(text, tone = "neutral") {
    ui.toast = { text, tone, until: now() + TOAST_MS };
    const el = $("toast");
    el.className = `toast show ${tone}`;
    el.textContent = text;
  }

  // ---------------------------------------------------------------- polling

  let pollTimer = 0;
  let inFlight = null;
  let pollSoon = false;

  function schedulePoll(ms) {
    clearTimeout(pollTimer);
    ui.nextPollAt = now() + ms;
    pollTimer = setTimeout(poll, ms);
  }

  function poll() {
    if (inFlight) return inFlight;
    clearTimeout(pollTimer);
    ui.nextPollAt = 0;
    const gen = ui.gen;
    inFlight = (async () => {
      let next = POLL_MS;
      try {
        const res = await api("GET", "/api/state");
        if (gen !== ui.gen) return;
        record(res);
        next = handlePoll(res);
      } catch {
        if (gen !== ui.gen) return;
        ui.lastStatus = "timeout";
        ui.lastPayload = '{ "error": "request timed out" }';
        next = failConn("wifi", "Request timed out — the Tufty is off the Wi-Fi.");
      } finally {
        if (gen === ui.gen) {
          inFlight = null;
          if (next != null) schedulePoll(pollSoon && ui.conn === "ok" ? Math.min(next, POLL_SOON_MS) : next);
          pollSoon = false;
          render();
        }
      }
    })();
    return inFlight;
  }

  function requestSoonPoll() {
    if (inFlight) pollSoon = true;
    else if (ui.conn === "ok") schedulePoll(POLL_SOON_MS);
  }

  function handlePoll(res) {
    if (res.status === 200) {
      applySnapshot(res.body);
      return POLL_MS;
    }
    if (res.status === 401) {
      failConn("auth", res.body.message);
      return null; // no retry loop: someone has to re-authorize and redeploy
    }
    if (res.status === 429) {
      const s = Number(res.headers["retry-after"]) || 5;
      ui.retryAt = now() + s * 1000;
      if (ui.conn !== "rate") toast(`Spotify asked us to slow down — retrying in ${s}s.`, "pending");
      ui.conn = "rate";
      ui.lastErr = { text: `429 rate limited, Retry-After ${s}s`, at: Date.now() };
      return s * 1000;
    }
    return failConn("spotify", `${res.status} ${res.body?.error || ""}`.trim());
  }

  const CONN_TEXT = {
    wifi: "Can't reach the Wi-Fi. Retrying…",
    spotify: "Spotify isn't responding. Retrying…",
    auth: "Spotify needs re-authorizing.",
  };

  function failConn(kind, detail) {
    const changed = ui.conn !== kind;
    ui.conn = kind;
    ui.lastErr = { text: detail, at: Date.now() };
    if (changed) toast(CONN_TEXT[kind], "error");
    ui.backoff = ui.backoff ? Math.min(ui.backoff * 2, BACKOFF_MAX_MS) : POLL_MS * 2;
    return ui.backoff;
  }

  function applySnapshot(body) {
    const prevConn = ui.conn;
    ui.conn = "ok";
    ui.backoff = 0;
    ui.retryAt = 0;
    if (prevConn !== "ok") {
      if (!ui.everOk) {
        toast(ui.mode === "live" ? "Connected to Spotify" : "Simulator ready", "success");
        if (!sessionHint) {
          sessionHint = true;
          setTimeout(() => toast("Tip: hold B for the menu, hold A for speakers"), TOAST_MS + 200);
        }
      } else if (prevConn !== "rate") toast("Back online", "success");
      ui.everOk = true;
    }

    ui.snap = body;
    ui.snapAt = now();

    const confirmedTransport = confirmTransport();
    confirmVolume();
    confirmTransfer();

    const item = body.playback?.item;
    const tid = item?.id ?? null;
    if (ui.lastTrackId && tid && tid !== ui.lastTrackId && !confirmedTransport && !ui.transport) {
      toast(`Now playing ${item.name} by ${item.artists}`);
    }
    ui.lastTrackId = tid;

    const v = body.device?.volume_percent;
    if (v > 0 && !ui.vol.pending && !ui.vol.holding) ui.lastNonZero = v;
  }
  let sessionHint = false;

  // -------------------------------------------------------------- commands

  const playback = () => ui.snap?.playback ?? null;
  const isPlaying = () => !!playback()?.is_playing;
  function progressNow() {
    const pb = playback();
    if (!pb) return 0;
    const p = pb.is_playing ? pb.progress_ms + (now() - ui.snapAt) : pb.progress_ms;
    return clamp(p, 0, pb.item.duration_ms);
  }

  function blockReason(kind, cmd) {
    switch (ui.conn) {
      case "connecting":
        return "Still connecting to Spotify…";
      case "rate":
        return `Spotify asked us to slow down — retrying in ${Math.max(1, Math.ceil((ui.retryAt - now()) / 1000))}s.`;
      case "ok":
        break;
      default:
        return CONN_TEXT[ui.conn];
    }
    const d = ui.snap?.device;
    if (!d) return "No speaker is active — hold A to pick one.";
    if (d.is_restricted) return `${d.name} can't be controlled from here.`;
    if (kind === "volume" && (!d.supports_volume || d.volume_percent == null)) return "Volume not available on this device.";
    if (kind === "transport" && !playback() && cmd !== "toggle") return "Nothing is playing — press B to start.";
    return null;
  }

  const CMD_LABEL = { previous: "Previous", next: "Next", play: "Play", pause: "Pause" };

  function reasonOf(res) {
    const e = res?.body?.error;
    if (res?.status === 429) return "Spotify asked us to slow down";
    if (e === "NO_ACTIVE_DEVICE") return "no speaker is active";
    if (e === "RESTRICTED_DEVICE") return "that speaker can't be controlled from here";
    if (e === "VOLUME_CONTROL_DISALLOW") return "this device has no volume control";
    if (e === "ALREADY_IN_STATE") return "Spotify refused it";
    if (res?.status === 401) return "Spotify needs re-authorizing";
    return "Spotify rejected it";
  }

  let seq = 0;
  function transport(cmd) {
    const why = blockReason("transport", cmd);
    if (why) {
      toast(why, "error");
      return;
    }
    let c = cmd;
    if (cmd === "toggle") {
      const t = ui.transport;
      const playingNow = t && (t.cmd === "play" || t.cmd === "pause") ? t.cmd === "play" : isPlaying();
      c = playingNow ? "pause" : "play";
    }
    const t = {
      cmd: c,
      want: c === "play" ? true : c === "pause" ? false : null,
      fromTrack: playback()?.item.id ?? null,
      fromProgress: progressNow(),
      sentAt: now(),
      accepted: false,
      still: false,
      rejected: null,
      gen: ui.gen,
      seq: ++seq,
    };
    ui.transport = t; // latest press wins; nothing is queued
    toast("Sending…", "pending");
    render();
    api("POST", `/api/${c}`)
      .then((res) => {
        if (ui.transport !== t || t.gen !== ui.gen) return;
        record(res);
        if (res.status === 202) {
          t.accepted = true;
          toast("Sent — waiting for Spotify…", "pending");
          requestSoonPoll();
        } else if (t.want !== null && res.body?.error === "ALREADY_IN_STATE") {
          // Spotify refuses to pause a paused player: wait for a poll to settle it.
          t.accepted = true;
          t.rejected = res;
          requestSoonPoll();
        } else failTransport(t, reasonOf(res));
        render();
      })
      .catch(() => {
        if (ui.transport === t && t.gen === ui.gen) failTransport(t, "the Wi-Fi isn't reachable");
        render();
      });
  }

  function failTransport(t, reason) {
    if (ui.transport === t) ui.transport = null;
    ui.failNote = `${CMD_LABEL[t.cmd]} didn't go through — ${reason}.`;
    toast(ui.failNote, "error");
  }

  function confirmTransport() {
    const t = ui.transport;
    if (!t || !t.accepted) return false;
    const pb = playback();
    let ok = false;
    if (t.want !== null) ok = !!pb && pb.is_playing === t.want;
    else if (t.cmd === "next") ok = !!pb && pb.item.id !== t.fromTrack;
    else if (t.cmd === "previous") ok = !!pb && (pb.item.id !== t.fromTrack || pb.progress_ms + 1500 < t.fromProgress);
    if (!ok) return false;
    ui.transport = null;
    ui.failNote = "";
    const title = pb.item.name;
    toast(t.cmd === "next" ? `Next: ${title}` : t.cmd === "previous" ? `Previous: ${title}` : t.want ? "Playing" : "Paused", "success");
    return true;
  }

  // Volume: Up/Down step by 5; holding ramps. While held, sends are throttled
  // to ~120 ms and the final value goes on release. Polls never overwrite a
  // held or unconfirmed value; a failure snaps back to the confirmed value.
  const confirmedVol = () => {
    const d = ui.snap?.device;
    return d && d.supports_volume ? d.volume_percent : null;
  };
  const shownVol = () => ui.vol.target ?? confirmedVol();

  function volStep(delta) {
    const why = blockReason("volume");
    if (why) {
      toast(why, "error");
      return false;
    }
    const v = clamp((shownVol() ?? 0) + delta, 0, 100);
    ui.vol.holding = true;
    setVolTarget(v, false);
    return true;
  }

  function volRelease() {
    if (!ui.vol.holding) return;
    ui.vol.holding = false;
    clearTimeout(ui.vol.timer);
    ui.vol.timer = 0;
    if (ui.vol.target != null && ui.vol.target !== ui.vol.lastSent) sendVolume(ui.vol.target);
    else if (ui.vol.target != null && !ui.vol.pending) ui.vol.target = null;
    render();
  }

  function setVolTarget(v, immediate) {
    ui.vol.target = v;
    if (v > 0) ui.lastNonZero = v;
    if (immediate) {
      clearTimeout(ui.vol.timer);
      ui.vol.timer = 0;
      sendVolume(v);
    } else if (!ui.vol.timer) {
      ui.vol.timer = setTimeout(() => {
        ui.vol.timer = 0;
        if (ui.vol.target != null && ui.vol.target !== ui.vol.lastSent) sendVolume(ui.vol.target);
      }, VOL_THROTTLE_MS);
    }
    render();
  }

  function sendVolume(v) {
    const p = { value: v, sentAt: now(), gen: ui.gen };
    ui.vol.pending = p;
    ui.vol.lastSent = v;
    api("POST", "/api/volume", { volume_percent: v })
      .then((res) => {
        if (p.gen !== ui.gen) return;
        record(res);
        if (res.status !== 202) {
          if (ui.vol.pending === p) revertVolume(reasonOf(res));
        } else requestSoonPoll();
        render();
      })
      .catch(() => {
        if (p.gen === ui.gen && ui.vol.pending === p) revertVolume("the Wi-Fi isn't reachable");
        render();
      });
  }

  function revertVolume(reason) {
    ui.vol.target = null;
    ui.vol.pending = null;
    ui.vol.lastSent = null;
    toast(`Volume didn't change — ${reason}.`, "error");
  }

  function confirmVolume() {
    const p = ui.vol.pending;
    if (!p || ui.vol.holding || ui.vol.target !== p.value) return;
    if (confirmedVol() !== p.value) return;
    ui.vol.pending = null;
    ui.vol.target = null;
    ui.vol.lastSent = null;
    toast(p.value === 0 ? "Muted" : `Volume ${p.value}%`, "success");
  }

  function toggleMute() {
    const why = blockReason("volume");
    if (why) {
      toast(why, "error");
      return;
    }
    const cur = shownVol() ?? 0;
    // 0% is mute, however it got there; unmuting restores the last level heard.
    if (cur === 0) setVolTarget(ui.lastNonZero || 50, true);
    else {
      ui.lastNonZero = cur;
      setVolTarget(0, true);
    }
  }

  // Transfer: the selected card shows "Connecting…" and only becomes Active
  // when a poll shows it active; otherwise it reverts after ~10 s.
  function transferTo(d) {
    if (["connecting", "wifi", "auth"].includes(ui.conn)) {
      toast(blockReason("transfer"), "error");
      return;
    }
    if (d.is_restricted) {
      toast(`${d.name} can't be controlled from here.`, "error");
      return;
    }
    if (d.is_active) return;
    const t = { id: d.id, name: d.name, sentAt: now(), gen: ui.gen };
    ui.transfer = t;
    toast(`Switching to ${d.name}…`, "pending");
    render();
    api("POST", "/api/transfer", { device_id: d.id })
      .then((res) => {
        if (t.gen !== ui.gen || ui.transfer !== t) return;
        record(res);
        if (res.status !== 202) {
          ui.transfer = null;
          toast(`Couldn't switch to ${d.name}.`, "error");
        } else requestSoonPoll();
        render();
      })
      .catch(() => {
        if (ui.transfer === t) {
          ui.transfer = null;
          toast(`Couldn't switch to ${d.name}.`, "error");
          render();
        }
      });
  }

  function confirmTransfer() {
    const t = ui.transfer;
    if (t && ui.snap?.device?.id === t.id) {
      ui.transfer = null;
      toast(`Playing on ${t.name}`, "success");
    }
  }

  function sync() {
    if (ui.conn === "rate") {
      toast(blockReason("sync"), "pending");
      return;
    }
    toast("Syncing…");
    poll(); // joins an in-flight poll instead of overlapping it
  }

  function setMode(mode) {
    if (mode === ui.mode) return;
    ui.gen++; // late responses from the old mode are ignored
    clearTimeout(pollTimer);
    inFlight = null;
    pollSoon = false;
    Object.assign(ui, { mode, conn: "connecting", everOk: false, snap: null, transport: null, transfer: null, failNote: "", lastTrackId: null, backoff: 0, retryAt: 0 });
    clearTimeout(ui.vol.timer);
    ui.vol = { target: null, holding: false, pending: null, timer: 0, lastSent: null };
    if (mode === "sim") simWorld = newWorld();
    toast(mode === "sim" ? "Simulator mode — no commands reach Spotify" : "Live mode");
    render();
    poll();
  }

  function setTheme(theme) {
    ui.theme = theme;
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      /* private mode: theme just won't persist */
    }
    lastCoverKey = "";
    toast(`Theme: ${theme === "latte" ? "Latte" : "Macchiato"}`);
    render();
  }
  const toggleTheme = () => setTheme(ui.theme === "latte" ? "macchiato" : "latte");

  function toggleLeds() {
    ui.leds = !ui.leds;
    try {
      localStorage.setItem(LEDS_KEY, ui.leds ? "on" : "off");
    } catch {
      /* private mode: the setting just won't persist */
    }
    toast(`LEDs: ${ui.leds ? "On" : "Off"}`);
    render();
  }

  // ---------------------------------------------------------------- screens

  function open(name) {
    if (screen() !== name) ui.stack.push(name);
    if (name === "diag") ui.scroll.diag = 0;
    if (name === "menu") ui.sel.menu = 0;
    if (name === "devices") {
      const list = ui.snap?.devices || [];
      const i = list.findIndex((d) => d.is_active);
      ui.sel.devices = Math.max(0, i);
    }
    render();
  }
  function back() {
    if (ui.stack.length > 1) ui.stack.pop();
    render();
  }
  function menuItems() {
    const n = ui.snap?.devices?.length ?? 0;
    return [
      { id: "devices", icon: ICONS.Speaker, label: "Devices", sub: ui.snap ? `${n} available` : "" },
      { id: "leds", icon: ICONS.Leds, label: "LEDs", sub: ui.leds ? "On" : "Off" },
      { id: "theme", icon: ICONS.Theme, label: "Theme", sub: ui.theme === "latte" ? "Latte" : "Macchiato" },
      { id: "diag", icon: ICONS.Diag, label: "Diagnostics", sub: ui.mode === "live" ? "Live" : "Simulator" },
      { id: "coffee", icon: ICONS.Coffee, label: "Buy me a coffee", sub: "" },
    ];
  }

  function menuSelect() {
    const item = menuItems()[ui.sel.menu];
    if (item.id === "leds") toggleLeds();
    else if (item.id === "theme") toggleTheme();
    else open(item.id);
    render();
  }

  function devicesSelect() {
    const list = ui.snap?.devices || [];
    const d = list[ui.sel.devices];
    if (d) transferTo(d);
  }

  function move(name, delta) {
    if (name === "devices" || name === "menu") {
      const n = name === "menu" ? menuItems().length : ui.snap?.devices?.length || 0;
      if (n) ui.sel[name] = clamp(ui.sel[name] + delta, 0, n - 1);
    } else ui.scroll[name] = Math.max(0, ui.scroll[name] + delta * 18);
    render();
    return true;
  }

  // Per-screen button behaviour. Up/Down act on press and repeat while held;
  // A/B/C act on release, or on the long-press action after HOLD_MS.
  const SCREENS = {
    now: {
      keys: () => [
        { glyph: GLYPH.prev, text: "Prev", pend: ui.transport?.cmd === "previous", off: !!blockReason("transport", "previous") },
        { glyph: isPlaying() ? GLYPH.pause : GLYPH.play, text: isPlaying() ? "Pause" : "Play", pend: ["play", "pause"].includes(ui.transport?.cmd), off: !!blockReason("transport", "toggle") },
        { glyph: GLYPH.next, text: "Next", pend: ui.transport?.cmd === "next", off: !!blockReason("transport", "next") },
      ],
      a: () => transport("previous"),
      b: () => transport("toggle"),
      c: () => transport("next"),
      holdA: () => open("devices"),
      holdB: () => open("menu"),
      holdC: toggleMute,
      up: () => volStep(5),
      down: () => volStep(-5),
      upDownRelease: volRelease,
      labels: { a: "Previous track; hold for devices", b: () => `${isPlaying() ? "Pause" : "Play"}; hold for menu`, c: "Next track; hold to mute", up: "Volume up", down: "Volume down" },
    },
    devices: {
      keys: () => [{ text: "‹ Back" }, { text: "Select" }, { text: "" }],
      a: back,
      b: devicesSelect,
      c: () => {},
      up: () => move("devices", -1),
      down: () => move("devices", 1),
      labels: { a: "Back", b: "Play on the selected device", c: "Nothing", up: "Previous device", down: "Next device" },
    },
    menu: {
      keys: () => [{ text: "‹ Back" }, { text: "Select" }, { text: "" }],
      a: back,
      b: menuSelect,
      c: () => {},
      up: () => move("menu", -1),
      down: () => move("menu", 1),
      labels: { a: "Back", b: "Select", c: "Nothing", up: "Previous item", down: "Next item" },
    },
    diag: {
      keys: () => [{ text: "‹ Back" }, { text: "Sync" }, { text: ui.mode === "live" ? "→ Sim" : "→ Live" }],
      a: back,
      b: sync,
      c: () => setMode(ui.mode === "live" ? "sim" : "live"),
      up: () => move("diag", -1),
      down: () => move("diag", 1),
      labels: { a: "Back", b: "Sync now", c: () => (ui.mode === "live" ? "Switch to Simulator" : "Switch to Live"), up: "Scroll up", down: "Scroll down" },
    },
    coffee: {
      keys: () => [{ text: "‹ Back" }, { text: "" }, { text: "" }],
      a: back,
      b: () => {},
      c: () => {},
      up: () => {},
      down: () => {},
      labels: { a: "Back", b: "Nothing", c: "Nothing", up: "Nothing", down: "Nothing" },
    },
  };

  // ------------------------------------------------------------------ input

  const held = {};

  function press(btn) {
    if (held[btn]) return;
    const s = SCREENS[screen()];
    const h = (held[btn] = { long: false, screen: screen() });
    setPressed(btn, true);
    if (btn === "up" || btn === "down") {
      const ok = s[btn]();
      if (ok !== false) {
        h.repeatStart = setTimeout(() => {
          h.repeat = setInterval(() => {
            if (SCREENS[screen()][btn]() === false) clearInterval(h.repeat);
          }, REPEAT_MS);
        }, REPEAT_DELAY_MS);
      }
    } else {
      const longFn = s[`hold${btn.toUpperCase()}`];
      if (longFn) {
        h.timer = setTimeout(() => {
          h.long = true;
          longFn();
        }, HOLD_MS);
      }
    }
  }

  function release(btn) {
    const h = held[btn];
    if (!h) return;
    delete held[btn];
    setPressed(btn, false);
    clearTimeout(h.timer);
    clearTimeout(h.repeatStart);
    clearInterval(h.repeat);
    if (btn === "up" || btn === "down") {
      const s = SCREENS[h.screen];
      if (s.upDownRelease && !held.up && !held.down) s.upDownRelease();
    } else if (!h.long && h.screen === screen()) SCREENS[screen()][btn]();
  }

  function setPressed(btn, on) {
    document.querySelector(`.hw[data-btn="${btn}"]`)?.classList.toggle("down", on);
    if (btn === "a" || btn === "b" || btn === "c") $(`key-${btn}`).classList.toggle("down", on);
  }

  document.querySelectorAll(".hw").forEach((el) => {
    const btn = el.dataset.btn;
    el.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      el.setPointerCapture?.(e.pointerId);
      press(btn);
    });
    el.addEventListener("pointerup", () => release(btn));
    el.addEventListener("pointercancel", () => release(btn));
    el.addEventListener("lostpointercapture", () => release(btn));
    el.addEventListener("contextmenu", (e) => e.preventDefault());
    // Keyboard activation of a focused hardware button (Enter/Space) is a short press.
    el.addEventListener("click", (e) => {
      if (e.detail !== 0) return;
      press(btn);
      release(btn);
    });
  });

  const KEYMAP = {
    a: "a", A: "a", ArrowLeft: "a", Escape: "a", Backspace: "a",
    b: "b", B: "b", " ": "b", Enter: "b",
    c: "c", C: "c", ArrowRight: "c",
    ArrowUp: "up", ArrowDown: "down",
  };

  function isFormField(el) {
    return el && (el.isContentEditable || /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName));
  }

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || isFormField(e.target)) return;
    if ((e.key === " " || e.key === "Enter") && e.target.closest?.("button, summary, a")) return;
    if (e.repeat) {
      if (KEYMAP[e.key]) e.preventDefault();
      return; // holds are measured from keydown to keyup, auto-repeat is ignored
    }
    if (e.key === "m" || e.key === "M") {
      toggleMute();
      render();
      return;
    }
    if (e.key === "t" || e.key === "T") {
      toggleTheme();
      return;
    }
    if (e.key === "l" || e.key === "L") {
      toggleLeds();
      return;
    }
    const btn = KEYMAP[e.key];
    if (!btn) return;
    e.preventDefault();
    // Escape/Backspace always mean Back, even on Now Playing, where A is Previous.
    if ((e.key === "Escape" || e.key === "Backspace") && screen() === "now") return;
    press(btn);
  });
  document.addEventListener("keyup", (e) => {
    const btn = KEYMAP[e.key];
    if (btn) release(btn);
  });
  window.addEventListener("blur", () => Object.keys(held).forEach(release));

  // ----------------------------------------------------------------- render

  let lastCoverKey = "";

  function header() {
    const d = ui.snap?.device;
    $("sim-tag").hidden = ui.mode !== "sim";
    $("out-name").textContent = ui.conn === "connecting" ? "Connecting…" : d ? d.name : "No Active Device";
    $("out-icon").innerHTML = d ? deviceIcon(d.type) : ICONS.None;
    const led = $("led");
    led.className = `led ${statusTone()}`;
    statusBar();
  }

  const pad2 = (n) => String(n).padStart(2, "0");
  // Arcs centred on the dot at (8, 10.4), radii 3, 6 and 9, from 45° to 135°.
  const WIFI_ARCS = ["M5.88 8.28A3 3 0 0 1 10.12 8.28", "M3.76 6.16A6 6 0 0 1 12.24 6.16", "M1.64 4.04A9 9 0 0 1 14.36 4.04"];
  let lastWifiKey = "";

  function statusBar() {
    const d = new Date();
    const hhmm = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
    const clock = $("clock");
    if (clock.textContent !== hhmm) {
      clock.textContent = hhmm;
      clock.dateTime = hhmm;
    }

    const up = wifiUp();
    const level = up ? wifiLevel() : 0;
    const wifiKey = `${up}|${level}`;
    if (wifiKey !== lastWifiKey) {
      lastWifiKey = wifiKey;
      const wifi = $("wifi");
      const arcs = WIFI_ARCS.map((p, i) => `<path d="${p}"${up && i < level ? "" : ' class="dim"'}/>`).join("");
      wifi.innerHTML = `<svg viewBox="0 0 16 12">${arcs}<circle class="dot${up ? "" : " dim"}" cx="8" cy="10.4" r="1.2"/>${up ? "" : '<path class="slash" d="M2.5 1.5l11 9.5"/>'}</svg>`;
      wifi.className = `wifi${up ? (level === 0 ? " weak" : "") : " off"}`;
      wifi.setAttribute("aria-label", up ? `Wi-Fi signal ${WIFI_WORDS[level].toLowerCase()}` : "Wi-Fi disconnected");
    }

    const pct = tufty.battery;
    const batt = $("batt");
    batt.className = `batt${tufty.usb ? " charging" : pct <= 10 ? " critical" : pct <= 20 ? " low" : ""}`;
    $("batt-fill").style.width = `${pct}%`;
    $("batt-bolt").hidden = !tufty.usb;
    $("batt-pct").textContent = `${pct}%`;
    batt.setAttribute("aria-label", `Battery ${pct}%${tufty.usb ? ", charging" : ""}`);
  }

  function statusTone() {
    if (["wifi", "spotify", "auth"].includes(ui.conn)) return "red";
    if (ui.conn === "connecting" || ui.conn === "rate") return "peach";
    if (!ui.snap?.device || !playback()) return "mauve";
    return isPlaying() ? "green" : "peach";
  }

  // The case lights follow the same confirmed playback as the header LED:
  // steady while playing, breathing while paused, dark otherwise.
  function lightsMode() {
    if (!ui.leds || !["ok", "rate"].includes(ui.conn)) return "off";
    if (!ui.snap?.device || !playback()) return "off";
    return isPlaying() ? "steady" : "pulse";
  }

  function caseLights() {
    const el = $("case-lights");
    const mode = lightsMode();
    if (el.dataset.mode !== mode) el.dataset.mode = mode;
  }

  function nowView() {
    const pb = playback();
    const d = ui.snap?.device;
    let title;
    let artist;
    let chip = "";
    let chipTone = "";
    let item = null;
    switch (ui.conn) {
      case "connecting":
        [title, artist, chip, chipTone] = ["Connecting…", "Talking to Spotify over Wi-Fi", "Wait", "peach"];
        break;
      case "wifi":
        [title, artist, chip, chipTone] = ["Can't reach the Wi-Fi", "Check the router. Retrying…", "Offline", "red"];
        break;
      case "spotify":
        [title, artist, chip, chipTone] = ["Spotify isn't responding", "Retrying…", "Error", "red"];
        break;
      case "auth":
        [title, artist, chip, chipTone] = ["Spotify needs re-authorizing", "Run the PC helper and redeploy.", "Auth", "red"];
        break;
      default:
        if (!d) [title, artist, chip, chipTone] = ["Nothing playing", "No speaker is active — hold A to pick one.", "No device", "mauve"];
        else if (!pb) [title, artist, chip, chipTone] = ["Spotify Idle", "Press B to play, or hold A for speakers.", "Idle", "mauve"];
        else {
          item = pb.item;
          title = item.name;
          artist = d.is_restricted ? `${d.name} can't be controlled from here.` : item.artists;
          [chip, chipTone] = pb.is_playing ? ["Now Playing", "green"] : ["Paused", "peach"];
        }
        if (ui.conn === "rate") [chip, chipTone] = [`Wait ${Math.max(1, Math.ceil((ui.retryAt - now()) / 1000))}s`, "peach"];
    }
    if (ui.transport && ui.conn === "ok") [chip, chipTone] = ["Sending…", "peach"];

    $("title").textContent = title;
    $("artist").textContent = artist;
    const chipEl = $("chip");
    chipEl.textContent = chip;
    chipEl.className = `chip ${chipTone}`;

    const playingOut = ui.conn === "ok" || ui.conn === "rate" ? !!pb?.is_playing : false;
    const stage = $("stage");
    stage.classList.toggle("out", playingOut);
    stage.classList.toggle("spin", playingOut);

    const cover = coverFor(item, ui.theme);
    const key = `${item?.id ?? ""}|${ui.theme}`;
    if (key !== lastCoverKey) {
      lastCoverKey = key;
      $("art").style.backgroundImage = cover.uri;
      $("vinyl-label").style.backgroundImage = cover.uri;
      $("screen").style.setProperty("--amb", cover.rgb);
    }
    $("art").classList.toggle("dim", !item);

    // progress (read-only), advances between polls, clamped, frozen when paused
    const dur = item ? item.duration_ms : 0;
    const p = item && (ui.conn === "ok" || ui.conn === "rate") ? progressNow() : 0;
    const pct = dur ? (p / dur) * 100 : 0;
    $("prog-fill").style.width = `${pct}%`;
    $("t-el").textContent = fmt(p);
    $("t-tot").textContent = fmt(dur);
    const prog = $("prog");
    prog.setAttribute("aria-valuenow", String(Math.round(pct)));
    prog.setAttribute("aria-valuetext", `${fmt(p)} of ${fmt(dur)}`);
    $("fail").textContent = ui.failNote;

    // volume
    const volEl = $("vol");
    const blocked = !!blockReason("volume");
    const v = shownVol();
    const pending = ui.vol.target != null;
    volEl.classList.toggle("off", blocked || v == null);
    volEl.classList.toggle("pending", pending);
    $("vol-fill").style.height = `${v ?? 0}%`;
    volEl.classList.toggle("muted", v === 0);
    $("vol-readout").textContent = v == null ? "—" : v === 0 ? "Mute" : `${v}%`;
  }

  let lastListHtml = null;
  function listView(name) {
    const list = $("list");
    let title = "";
    let badge = "";
    let html = "";
    if (name === "devices") {
      title = "Devices";
      const devs = ui.snap?.devices;
      if (!devs) html = `<div class="empty">Looking for devices…</div>`;
      else {
        badge = `${devs.length} available`;
        if (!devs.length) html = `<div class="empty">No devices found — open Spotify on your phone, computer, or speaker.</div>`;
        ui.sel.devices = clamp(ui.sel.devices, 0, Math.max(0, devs.length - 1));
        html += devs
          .map((d, i) => {
            const connecting = ui.transfer?.id === d.id;
            const cls = ["row", i === ui.sel.devices && "sel", d.is_active && "active", connecting && "connecting", d.is_restricted && "restricted"].filter(Boolean).join(" ");
            const sub = connecting ? "Connecting…" : d.is_active ? "Active" : d.is_restricted ? "Restricted" : d.supports_volume ? d.type : `${d.type} · no volume`;
            const icon = d.is_restricted ? ICONS.Lock : deviceIcon(d.type);
            return `<div class="${cls}" data-i="${i}"><span class="ico">${icon}</span><span class="lbl">${esc(d.name)}</span><span class="sub">${esc(sub)}</span></div>`;
          })
          .join("");
      }
    } else if (name === "menu") {
      title = "Menu";
      html = menuItems()
        .map((m, i) => `<div class="row${i === ui.sel.menu ? " sel" : ""}"><span class="ico">${m.icon}</span><span class="lbl">${esc(m.label)}</span><span class="sub">${esc(m.sub)}</span></div>`)
        .join("");
    } else if (name === "diag") {
      title = "Diagnostics";
      badge = ui.mode === "live" ? "Live" : "Simulator";
      const conn = {
        connecting: "Connecting…",
        ok: "Connected",
        wifi: "Wi-Fi unreachable",
        spotify: "Spotify unavailable",
        auth: "Authorization expired",
        rate: `Rate limited · ${Math.max(0, Math.ceil((ui.retryAt - now()) / 1000))}s`,
      }[ui.conn];
      const nextPoll = ui.conn === "auth" ? "stopped" : ui.nextPollAt ? `${Math.max(0, (ui.nextPollAt - now()) / 1000).toFixed(1)}s` : inFlight ? "in flight" : "—";
      const pend = ui.transport ? `${ui.transport.cmd} · ${ui.transport.accepted ? "accepted" : "sending"}` : ui.vol.pending ? `volume ${ui.vol.pending.value}%` : ui.transfer ? `transfer → ${ui.transfer.name}` : "none";
      html = `<div class="diag" style="transform:translateY(${-ui.scroll.diag}px)">
        ${ui.conn === "auth" ? `<p class="banner">Run tools/auth_helper.py on your PC, update config.local and redeploy TuftLoco.</p>` : ""}
        <dl>
          <dt>Mode</dt><dd>${ui.mode === "live" ? "Live (mock Spotify)" : "Simulator — sends nothing"}</dd>
          <dt>Status</dt><dd>${esc(conn)}</dd>
          <dt>Wi-Fi</dt><dd>${wifiUp() ? `${esc(String(tufty.rssi).replace("-", "−"))} dBm · ${WIFI_WORDS[wifiLevel()]}` : "Disconnected"}</dd>
          <dt>Battery</dt><dd>${tufty.battery}% · ${tufty.usb ? "charging (USB)" : "on battery"}</dd>
          <dt>Last poll</dt><dd>HTTP ${esc(ui.lastStatus)}${ui.snapAt ? ` · ok ${((now() - ui.snapAt) / 1000).toFixed(1)}s ago` : ""}</dd>
          <dt>Next poll</dt><dd>${esc(nextPoll)}</dd>
          <dt>Pending</dt><dd>${esc(pend)}</dd>
          <dt>Last error</dt><dd>${ui.lastErr ? esc(`${new Date(ui.lastErr.at).toLocaleTimeString()} ${ui.lastErr.text}`) : "none"}</dd>
        </dl>
        <pre>${esc(ui.lastPayload)}</pre></div>`;
    } else if (name === "coffee") {
      title = "Buy me a coffee";
      const shortUrl = esc(COFFEE_URL.replace("https://", ""));
      // On the Tufty the QR is the only way out; in the demo the QR and the button are also links.
      html = `<div class="coffee">
        <div class="coffee-main">
          <a class="qr" href="${COFFEE_URL}" target="_blank" rel="noopener" tabindex="-1" aria-hidden="true">${qrSvg(COFFEE_QR)}</a>
          <div class="coffee-text">
            ${bmcLogo("coffee-logo")}
            <p class="coffee-lead">Enjoying TuftLoco?</p>
            <p class="coffee-body">Every coffee keeps the music playing.<br>Scan to queue one up.</p>
          </div>
        </div>
        <a class="coffee-btn" href="${COFFEE_URL}" target="_blank" rel="noopener" aria-label="Buy me a coffee (opens ${shortUrl})">${bmcLogo("coffee-btn-logo")}<span>${shortUrl}</span></a>
      </div>`;
    }
    $("list-title").textContent = title;
    $("list-badge").textContent = badge;
    $("view-list").classList.toggle("no-scroll", name === "coffee");
    // render() runs every 250 ms; rewriting identical markup would recreate the coffee link and drop its focus.
    if (html !== lastListHtml) {
      lastListHtml = html;
      list.innerHTML = html;
    }

    const selIndex = name === "devices" ? ui.sel.devices : name === "menu" ? ui.sel.menu : -1;
    if (selIndex >= 0) {
      const row = list.querySelectorAll(".row")[selIndex];
      if (row) {
        const top = row.offsetTop;
        const visible = list.clientHeight;
        list.scrollTop = clamp(list.scrollTop, top + row.offsetHeight - visible, top);
      }
    }
  }

  function keysView() {
    const s = SCREENS[screen()];
    const keys = s.keys();
    ["a", "b", "c"].forEach((id, i) => {
      const k = keys[i];
      const el = $(`key-${id}`);
      if (!k.text) {
        el.innerHTML = "";
        return;
      }
      el.innerHTML = `<b>${id.toUpperCase()}</b>${k.glyph || ""}<span>${esc(k.text)}</span>`;
      el.classList.toggle("off", !!k.off);
      el.classList.toggle("pending", !!k.pend);
      el.setAttribute("aria-busy", k.pend ? "true" : "false");
    });
    for (const [btn, label] of Object.entries(s.labels)) {
      const text = typeof label === "function" ? label() : label;
      document.querySelector(`.hw[data-btn="${btn}"]`)?.setAttribute("aria-label", `Button ${btn === "up" || btn === "down" ? btn[0].toUpperCase() + btn.slice(1) : btn.toUpperCase()}: ${text}`);
    }
  }

  function render() {
    $("screen").dataset.theme = ui.theme;
    header();
    caseLights();
    const name = screen();
    $("view-now").hidden = name !== "now";
    $("view-list").hidden = name === "now";
    if (name === "now") nowView();
    else listView(name);
    keysView();
  }

  // Timeouts, "still waiting", toasts and the progress clock.
  function tick() {
    const t = now();
    const tr = ui.transport;
    if (tr) {
      if (tr.accepted && !tr.still && t - tr.sentAt > STILL_WAITING_MS) {
        tr.still = true;
        if (!tr.rejected) toast("Still waiting for Spotify…", "pending");
      }
      if (t - tr.sentAt > CONFIRM_MS) failTransport(tr, tr.rejected ? "Spotify refused it" : "Spotify didn't confirm it");
    }
    if (ui.vol.pending && !ui.vol.holding && t - ui.vol.pending.sentAt > CONFIRM_MS) revertVolume("Spotify didn't confirm it");
    if (ui.transfer && t - ui.transfer.sentAt > CONFIRM_MS) {
      const name = ui.transfer.name;
      ui.transfer = null;
      toast(`Couldn't switch to ${name}.`, "error");
    }
    if (ui.toast && t > ui.toast.until) {
      ui.toast = null;
      $("toast").classList.remove("show");
    }
    render();
  }

  // --------------------------------------------------------------- demo lab

  function renderLog() {
    const el = $("log");
    if (!el) return;
    el.innerHTML = cloud.log
      .slice(0, 20)
      .map((r) => {
        const cls = r.status === 200 || r.status === 202 ? "ok" : r.status === 429 ? "warn" : "err";
        return `<li><span class="st ${cls}">${esc(r.status)}</span><span>${esc(r.method)} ${esc(r.path)}</span><span class="ms">${r.ms} ms</span></li>`;
      })
      .join("");
  }

  function labChanged() {
    if (ui.mode !== "live") toast("Simulator mode ignores the demo lab");
    if (ui.conn !== "rate" && ui.conn !== "ok") poll();
    else requestSoonPoll();
  }

  const SCENARIOS = {
    normal: () => (cloud.world = newWorld()),
    idle: (w) => Object.assign(w, { idle: true, playing: false }),
    noactive: (w) => (w.activeId = null),
    nodevices: (w) => Object.assign(w, { devices: [], activeId: null }),
    restricted: (w) => Object.assign(w, { activeId: "kitchen", idle: false }),
    novolume: (w) => Object.assign(w, { activeId: "tv", idle: false }),
  };

  document.querySelectorAll("[data-scenario]").forEach((b) =>
    b.addEventListener("click", () => {
      const w = cloud.world;
      advance(w);
      if (b.dataset.scenario !== "normal" && w.devices.length === 0) cloud.world = newWorld();
      SCENARIOS[b.dataset.scenario](cloud.world);
      labChanged();
    }),
  );

  document.querySelectorAll('input[name="fault"]').forEach((r) =>
    r.addEventListener("change", () => {
      cloud.fault = r.value;
      labChanged();
    }),
  );

  $("rate-limit").addEventListener("click", () => {
    cloud.rateUntil = now() + 8000;
    labChanged();
  });

  $("latency").addEventListener("input", (e) => {
    cloud.latency = Number(e.target.value);
    $("latency-out").textContent = `${cloud.latency} ms`;
  });

  // The Tufty's hardware state is local, so it shows at once (also in Simulator mode).
  $("rssi").addEventListener("input", (e) => {
    tufty.rssi = Number(e.target.value);
    $("rssi-out").textContent = `${String(tufty.rssi).replace("-", "−")} dBm`;
    render();
  });
  $("battery").addEventListener("input", (e) => {
    tufty.battery = Number(e.target.value);
    $("battery-out").textContent = `${tufty.battery}%`;
    render();
  });
  $("usb").addEventListener("change", (e) => {
    tufty.usb = e.target.checked;
    render();
  });

  document.querySelectorAll("[data-else]").forEach((b) =>
    b.addEventListener("click", () => {
      const w = cloud.world;
      advance(w);
      const dev = activeOf(w);
      switch (b.dataset.else) {
        case "next":
          if (dev && !w.idle) applyCmd(w, "next");
          break;
        case "toggle":
          if (dev) applyCmd(w, w.playing && !w.idle ? "pause" : "play");
          break;
        case "volume":
          if (dev?.supportsVolume) dev.volume = 5 * Math.round((10 + Math.random() * 80) / 5);
          break;
        case "transfer": {
          const options = w.devices.filter((d) => !d.restricted && d.id !== w.activeId);
          if (options.length) applyCmd(w, "transfer", options[Math.floor(Math.random() * options.length)].id);
          break;
        }
      }
      labChanged();
    }),
  );

  // Scale the 820x700 Tufty to fit the viewport.
  function fit() {
    const page = document.querySelector(".page");
    const style = getComputedStyle(page);
    const avail = Math.min(840, page.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight));
    const s = Math.min(1, avail / 820, (window.innerHeight - 48) / 700);
    document.documentElement.style.setProperty("--s", String(Math.max(0.3, s)));
  }
  window.addEventListener("resize", fit);

  // Poll right away when the page becomes visible again; pause while hidden.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) clearTimeout(pollTimer);
    else if (ui.conn !== "auth") poll();
  });

  fit();
  render();
  renderLog();
  setInterval(tick, 250);
  poll();

  // Exposed for poking at the demo from the browser console.
  window.tuftloco = { ui, cloud, sync, setMode, toggleTheme };
})();
