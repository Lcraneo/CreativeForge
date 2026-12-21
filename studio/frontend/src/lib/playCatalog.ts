import type { GameScene, PlaytestPreviews, SceneSummary } from "../types";
import catalog from "../pages/publicPlay.json";

// Only the playable routes use bundled media. The normal Studio router and
// locally generated asset IDs are left alone on backend-backed installations.
import { bundledPlay } from "./playMode";
export { bundledPlay };

export const players = catalog.players;
export const scenes = catalog.scenes as GameScene[];
const enemies: Record<string, PlaytestPreviews> = catalog.enemies;

export function playerFor(id: string | null) {
  return players.find((player) => player.id === id) ?? players[0];
}

export function sceneFor(type: "parkour" | "pve", id: string | null) {
  const choices = scenes.filter((s) => s.gameplay.type === type);
  return choices.find((s) => s.id === id) ?? choices[0];
}

export function trialFor(type: "parkour" | "pve", params: URLSearchParams) {
  if (!bundledPlay) return undefined;
  return {
    scene: sceneFor(type, params.get("scene")),
    motion: playerFor(params.get("asset")).motion,
    enemies,
  };
}

export type Trial = NonNullable<ReturnType<typeof trialFor>>;

export function stageMotion(id: string, actions: string[]): PlaytestPreviews {
  const { motion } = playerFor(id);
  const strips = Object.fromEntries(
    Object.entries(motion.strips).filter(([key]) => actions.includes(key)),
  );
  return {
    actions: Object.keys(strips),
    source: "sprite",
    strips,
    previews: Object.fromEntries(Object.entries(strips).map(([key, strip]) => [key, strip.url])),
  };
}

export function summarizeScene(scene: GameScene): SceneSummary {
  const { gameplay, theme } = scene;
  return {
    id: scene.id,
    title: scene.title,
    prompt: theme.summary,
    status: scene.status,
    stage: scene.generation.stage,
    gameplay_type: gameplay.type,
    difficulty: gameplay.difficulty,
    background_url: theme.background_url,
    background_count: theme.background_urls?.length,
    coin_count: gameplay.type === "parkour" ? gameplay.level?.coins.length ?? 0 : 0,
    enemy_count: gameplay.type === "pve"
      ? gameplay.campaign?.stages.reduce((n, stage) => n + stage.enemies.length, 0)
      : undefined,
    created_at: scene.created_at,
    error: scene.error,
  };
}
