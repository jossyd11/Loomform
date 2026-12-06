import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { check, LIMITS, measure, problems, runBuild, stripExport } from "./core";

const fixtures = import.meta.glob("./fixtures/*.js", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

describe("generated models run in the browser sandbox code path", () => {
  const entries = Object.entries(fixtures);
  it("has the six generated fixtures", () => {
    expect(entries.map(([k]) => k.split("/").pop()).sort()).toEqual(["barrel.js", "crate.js", "lamp.js", "mug.js", "table.js", "vase.js"]);
  });

  for (const [path, code] of entries) {
    const name = path.split("/").pop()!.replace(".js", "");
    it(`${name}: builds a sensible model inside the budgets`, () => {
      const r = check(THREE, code);
      expect(r.error).toBeUndefined();
      expect(r.problems).toEqual([]);
      expect(r.ok).toBe(true);
      const m = r.metrics!;
      expect(m.meshes).toBeGreaterThanOrEqual(1);
      expect(m.triangles).toBeGreaterThan(10);
      expect(m.triangles).toBeLessThan(LIMITS.triangles);
      expect(Math.max(...m.size)).toBeGreaterThan(0.3);
      expect(Math.max(...m.size)).toBeLessThan(5);
      expect(m.materials).toBeGreaterThanOrEqual(1);
    });
  }

  it("the crate is about as wide as tall, the lamp is tall and thin", () => {
    const crate = check(THREE, fixtures["./fixtures/crate.js"]).metrics!;
    const lamp = check(THREE, fixtures["./fixtures/lamp.js"]).metrics!;
    expect(crate.size[1] / crate.size[0]).toBeGreaterThan(0.6);
    expect(crate.size[1] / crate.size[0]).toBeLessThan(1.1);
    expect(lamp.size[1] / lamp.size[0]).toBeGreaterThan(2);
  });
});

describe("the sandbox core", () => {
  it("drops the export keyword", () => {
    expect(stripExport("// c\nexport function build(THREE) { return 1; }")).toContain("function build(THREE)");
    expect(stripExport("export function build(THREE) {}").startsWith("export")).toBe(false);
  });
  it("reports a model that throws, instead of crashing", () => {
    const r = check(THREE, "export function build(THREE) { throw new Error('boom'); }");
    expect(r.ok).toBe(false);
    expect(r.error).toBe("boom");
  });
  it("refuses a build that does not return a group", () => {
    expect(check(THREE, "export function build(THREE) { return 42; }").error).toMatch(/must return the group/);
  });
  it("flags empty, huge and broken models", () => {
    const empty = check(THREE, "export function build(THREE) { return new THREE.Group(); }");
    expect(empty.problems.join()).toMatch(/no meshes/);
    const root = new THREE.Group();
    root.add(new THREE.Mesh(new THREE.BoxGeometry(5000, 1, 1)));
    expect(problems(measure(THREE, root)).join()).toMatch(/enormous/);
    const tiny = new THREE.Group();
    tiny.add(new THREE.Mesh(new THREE.BoxGeometry(0.0001, 0.0001, 0.0001)));
    expect(problems(measure(THREE, tiny)).join()).toMatch(/tiny/);
    const nan = new THREE.Group();
    const m = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1));
    m.position.x = NaN;
    nan.add(m);
    expect(problems(measure(THREE, nan)).join()).toMatch(/NaN/);
  });
  it("counts triangles including indexed and non-indexed geometry", () => {
    const g = new THREE.Group();
    g.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1))); // 12
    g.add(new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1).toNonIndexed())); // 12
    expect(measure(THREE, g).triangles).toBe(24);
  });
  it("hides the page's globals from the code as a second layer", () => {
    const code = "export function build(THREE) { const r = new THREE.Group(); r.name = [typeof window, typeof document, typeof fetch, typeof process, typeof globalThis].join(','); return r; }";
    expect(runBuild(THREE, code).name).toBe("undefined,undefined,undefined,undefined,undefined");
  });
});
