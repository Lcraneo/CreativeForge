// @vitest-environment node
import { readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { createPveRuntime } from "../lib/pve";
import { initialPlayer, stepPlayer } from "../lib/arcade";
import type { GameScene } from "../types";
import { playerFor, sceneFor, stageMotion, summarizeScene } from "../lib/playCatalog";
import catalog from "./publicPlay.json";

describe("public play package", () => {
  it("binds the default and selected players to their own four stage actions", () => {
    expect(playerFor(null).id).toBe("night");
    expect(playerFor("missing").id).toBe("night");
    for (const id of ["night", "sword"]) {
      expect(playerFor(id).id).toBe(id);
      for (const actions of [["idle", "walk"], ["run", "jump"]]) {
        const motion = stageMotion(id, actions);
        expect(motion.actions).toEqual(actions);
        for (const action of actions) {
          expect(motion.strips?.[action].url).toBe("/play/" + id + "-" + action + ".webp");
        }
      }
    }
  });

  it("keeps the selected scene and starts each gameplay mode with a compatible scene", () => {
    for (const scene of catalog.scenes as GameScene[]) {
      expect(sceneFor(scene.gameplay.type, scene.id).id).toBe(scene.id);
      expect(summarizeScene(scene).background_url).toBe(scene.theme.background_urls?.[0]);
      expect(sceneFor(scene.gameplay.type, null).gameplay.type).toBe(scene.gameplay.type);
    }
  });

  it("ships exactly the linked media for the approved cast and scenes", () => {
    expect(catalog.players.map((p) => p.id)).toEqual(["night", "sword"]);
    expect(Object.keys(catalog.enemies).sort()).toEqual([
      "ast13614",
      "ast45966",
      "ast49215",
      "ast87216",
      "ast87416",
    ]);
    const media = new Set<string>();
    const add = (url: string) => {
      expect(url).toMatch(/^\/play\/[\w-]+\.webp$/);
      media.add(url.slice(6));
    };
    for (const p of catalog.players) {
      add(p.portrait);
      expect(p.motion.actions).toEqual(expect.arrayContaining(["idle", "walk", "run", "jump"]));
    }
    for (const item of [
      ...catalog.players.map((p) => p.motion),
      ...Object.values(catalog.enemies),
    ]) {
      expect(item.actions).toEqual(Object.keys(item.strips));
      expect(Object.values(item.previews)).toEqual(Object.values(item.strips).map((s) => s.url));
      for (const strip of Object.values(item.strips)) {
        expect(strip.frames).toBeGreaterThan(1);
        add(strip.url);
      }
    }
    for (const s of catalog.scenes) s.theme.background_urls.forEach(add);
    expect(readdirSync("public/play").sort()).toEqual([...media].sort());
    for (const file of media) {
      const bytes = readFileSync("public/play/" + file);
      expect(bytes.toString("ascii", 8, 12)).toBe("WEBP");
      expect(bytes.readUInt32LE(4) + 8).toBe(bytes.length);
    }
    expect(JSON.stringify(catalog)).not.toMatch(/https?:|\/api\/|token|secret|\\\\/i);
  });

  it("loads the real levels with no unresolved enemies or backgrounds", () => {
    expect(new Set(catalog.scenes.map((s) => s.id)).size).toBe(6);
    for (const scene of catalog.scenes as GameScene[]) {
      expect(scene.status).toBe("ready");
      if (scene.gameplay.type === "pve") {
        const campaign = scene.gameplay.campaign!;
        expect(createPveRuntime(campaign).enemies.length).toBeGreaterThan(0);
        expect(campaign.stages).toHaveLength(3);
        for (const stage of campaign.stages) {
          expect(scene.theme.background_urls).toContain(stage.background_url);
          for (const enemy of stage.enemies) expect(catalog.enemies).toHaveProperty(enemy.asset_id);
        }
      } else {
        const level = scene.gameplay.level!;
        const start = initialPlayer(level);
        const next = stepPlayer(
          start,
          { left: false, right: true, run: true, jump: true },
          level,
          1 / 60,
        );
        expect(next.x).toBeGreaterThan(start.x);
        expect(next.y).toBeLessThan(start.y);
      }
    }
  });
});
