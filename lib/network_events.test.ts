import test, { describe } from "node:test";
import assert from "node:assert/strict";
import {
  calculateBeamCount,
  computeRingLayout,
  normalizeVisualEvent,
  parseCliLineToVisualEvents,
} from "./network_events";

describe("Radial Network Beam & Event Normalization", () => {
  test("scales red/green arcs by ~100 characters while keeping file reads to 1 white pulse", () => {
    assert.equal(calculateBeamCount("read", 500), 1);
    assert.equal(calculateBeamCount("add", 300), 3);
    assert.equal(calculateBeamCount("delete", 200), 2);
  });

  test("normalizes visual events with exact requested hex colors", () => {
    const read = normalizeVisualEvent({ type: "read", filePath: "./server.ts" }, "v1", "2026-11-25T00:00:00Z");
    const add = normalizeVisualEvent({ type: "add", filePath: "web/app.js", charCount: 280 }, "v2", "2026-11-25T00:00:00Z");
    const del = normalizeVisualEvent({ type: "delete", filePath: "web/styles.css", charCount: 190 }, "v3", "2026-11-25T00:00:00Z");
    assert.equal(read.color, "#FFFFFF");
    assert.equal(add.color, "#34C759");
    assert.equal(add.beamCount, 3);
    assert.equal(del.color, "#FF3B30");
    assert.equal(del.beamCount, 2);
  });
});

describe("CLI Event & Stdout Parser", () => {
  test("parses structured CLI tags and natural read/add/delete output", () => {
    const ev1 = parseCliLineToVisualEvents("[ADD +250] web/app.js", ["web/app.js"]);
    assert.equal(ev1[0].type, "add");
    assert.equal(ev1[0].charCount, 250);

    const ev2 = parseCliLineToVisualEvents("cat server.ts", ["server.ts"]);
    assert.equal(ev2[0].type, "read");
  });

  test("parses git diff stat lines into both green add and red delete events", () => {
    const evs = parseCliLineToVisualEvents("server.ts | 10 +++++-----", ["server.ts"]);
    assert.equal(evs.length, 2);
    assert.equal(evs[0].type, "add");
    assert.equal(evs[1].type, "delete");
  });

  test("resolves basenames against known workspace files", () => {
    const evs = parseCliLineToVisualEvents("read app.js", ["web/app.js", "server.ts"]);
    assert.equal(evs[0].filePath, "web/app.js");
  });
});

describe("Circular Ring Layout Geometry", () => {
  test("positions grouped project nodes cleanly around the ring circumference", () => {
    const layout = computeRingLayout(
      [
        { id: "a", path: "server.ts", label: "server.ts", group: "root", size: 100, lines: 10 },
        { id: "b", path: "web/app.js", label: "app.js", group: "web", size: 200, lines: 20 },
      ],
      200,
      200,
      100
    );
    assert.equal(layout.length, 2);
    assert.ok(Math.abs(Math.hypot(layout[0].x - 200, layout[0].y - 200) - 100) < 0.001);
  });
});
