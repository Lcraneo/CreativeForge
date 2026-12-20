import { useEffect } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { preloadImage } from "../lib/preload";
import { Button, cx } from "../components/ui";
import type { GameScene, PlaytestPreviews } from "../types";
import { ArcadeContent } from "./ArcadeStage";
import { PveContent } from "./PveStage";
import catalog from "./publicPlay.json";

export interface Trial {
  scene: GameScene;
  motion: PlaytestPreviews;
  enemies: Record<string, PlaytestPreviews>;
}

const scenes = catalog.scenes as GameScene[];
const enemies: Trial["enemies"] = catalog.enemies;
const players = catalog.players as Array<{
  id: string;
  name: string;
  portrait: string;
  motion: PlaytestPreviews;
}>;

function stageUrl(scene: GameScene, id: string) {
  return `/${scene.gameplay.type === "pve" ? "pve" : "arcade"}?scene=${scene.id}&asset=${id}`;
}

async function loadStage({ scene, motion, enemies }: Trial) {
  const urls = new Set([...Object.values(motion.previews), ...scene.theme.background_urls!]);
  if (scene.gameplay.type === "pve") {
    for (const stage of scene.gameplay.campaign!.stages) {
      for (const enemy of stage.enemies) {
        Object.values(enemies[enemy.asset_id].previews).forEach((url) => urls.add(url));
      }
    }
  }
  await Promise.all(Array.from(urls, (url) => preloadImage(url)));
  return true;
}

export default function PublicPlay() {
  const [params] = useSearchParams();
  const { pathname } = useLocation();
  const choosing = pathname === "/scenes";
  const isPve = pathname === "/pve";
  const scene =
    scenes.find((s) => s.id === params.get("scene") && (s.gameplay.type === "pve") === isPve) ??
    scenes.find((s) => (s.gameplay.type === "pve") === isPve)!;
  const player = players.find((p) => p.id === params.get("asset")) ?? players[0];
  const trial = { scene, motion: player.motion, enemies };
  const Stage = isPve ? PveContent : ArcadeContent;
  const key = scene.id + ":" + player.id;
  const ready = useQuery({
    queryKey: ["trial-media", key],
    queryFn: () => loadStage(trial),
    enabled: !choosing,
    staleTime: Infinity,
  });

  useEffect(() => {
    window.scrollTo(0, 0);
  }, [key, choosing]);

  return (
    <main className="min-h-screen bg-canvas max-md:[&>div>header]:hidden">
      <header className="border-b border-line bg-paper">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-3 px-4 py-3 md:px-6">
          <h1 className="mr-auto font-serif text-xl font-black max-md:sr-only">
            CreativeForge <span className="text-sm font-medium text-ink-3">在线试玩</span>
          </h1>
          <nav aria-label="选择角色" className="flex flex-wrap gap-2 max-md:mx-auto">
            {players.map((p) => (
              <Link
                key={p.id}
                to={choosing ? "/scenes?asset=" + p.id : stageUrl(scene, p.id)}
                aria-current={player.id === p.id ? "true" : undefined}
                className={cx(
                  "flex items-center gap-1 rounded-lg border px-2 py-1 text-xs",
                  player.id === p.id
                    ? "border-primary bg-primary text-paper"
                    : "border-line bg-canvas hover:border-primary",
                )}
              >
                <img
                  className="h-10 w-9 max-sm:w-7 rounded bg-surface-1 object-contain"
                  src={p.portrait}
                  alt=""
                />
                {p.name}
              </Link>
            ))}
          </nav>
        </div>
      </header>
      <nav
        aria-label="选择场景"
        className={cx(
          "mx-auto grid max-w-[1440px] gap-2 px-4 pt-4 md:px-6",
          choosing ? "grid-cols-2 lg:grid-cols-3" : "grid-cols-3 md:grid-cols-6",
        )}
      >
        {scenes.map((s) => (
          <Link
            key={s.id}
            to={stageUrl(s, player.id)}
            aria-current={!choosing && s.id === scene.id ? "page" : undefined}
            className={cx(
              "relative overflow-hidden rounded-lg bg-ink text-white hover:brightness-125",
              !choosing && s.id === scene.id && "ring-2 ring-primary ring-offset-2",
              choosing ? "aspect-video" : "h-16",
            )}
          >
            <img
              src={s.theme.background_url!}
              className="absolute inset-0 h-full w-full object-cover"
              alt=""
            />
            <span className="absolute inset-0 flex flex-col justify-end bg-gradient-to-t from-black/90 to-black/10 px-2 py-1 text-xs font-semibold [text-wrap:balance] md:px-3 md:py-2">
              <span className="text-[10px] font-normal tracking-widest text-white/90">
                {s.gameplay.type === "pve" ? "战斗" : "跑酷"}
              </span>
              {s.title}
            </span>
          </Link>
        ))}
      </nav>
      {!choosing &&
        (ready.isSuccess ? (
          <Stage key={key} selected={player} trial={trial} />
        ) : (
          <div role="status" className="grid min-h-64 place-content-center gap-4 text-center">
            {ready.isError ? (
              <>
                <p>未能加载角色或场景，请检查网络后重试。</p>
                <Button onClick={() => void ready.refetch()}>重新加载</Button>
              </>
            ) : (
              "正在加载" + player.name + "和" + scene.title + "…"
            )}
          </div>
        ))}
    </main>
  );
}
