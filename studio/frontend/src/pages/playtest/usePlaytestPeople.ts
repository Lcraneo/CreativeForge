import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { bundledPlay, players } from "../../lib/playCatalog";

export interface PlayablePerson {
  id: string;
  asset_id: string;
  name: string | null;
  image: { url: string };
}

const builtIns = players.map(({ id, name, portrait }) => ({
  id, asset_id: id, name, image: { url: portrait },
}));

export function usePlaytestPeople(enabled = true) {
  const history = useQuery({
    queryKey: ["playtest-people"],
    queryFn: () => api.listHistory({ kind: "character", limit: 12 }),
    enabled: enabled && !bundledPlay,
    select: ({ records }): PlayablePerson[] => records.flatMap((record) => {
      const url = record.image?.url || record.asset?.image?.url;
      if (!record.asset_id || record.asset?.pve_enemy || !url) return [];
      return [{ id: record.id, asset_id: record.asset_id, name: record.name, image: { url } }];
    }),
  });
  return { people: bundledPlay ? builtIns : history.data ?? [], loading: history.isLoading };
}
