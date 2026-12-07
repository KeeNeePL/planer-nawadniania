// The zones of a plan as the owner edits them: a list of zones, each the ids of its heads, numbered from 1 in the
// order they stand. Pure, so the rules of editing are tested without a map. The client sends the list whole; the
// server finds what each zone draws and judges it.
import type { Head, Zone } from "../api/types";
import { toLatLng, type LatLng } from "../geometry/projection";

type ZoneDrafts = string[][];

export function draftsOf(zones: Zone[]): ZoneDrafts {
  return zones.map((zone) => [...zone.headIds]);
}

function withoutHeads(drafts: ZoneDrafts, ids: ReadonlySet<string>): ZoneDrafts {
  return drafts.map((zone) => zone.filter((id) => !ids.has(id)));
}

// The heads in zone `number`, which they leave any other for.
export function assignHeads(drafts: ZoneDrafts, ids: ReadonlySet<string>, number: number): ZoneDrafts {
  return drafts.map((zone, index) =>
    index === number - 1 ? [...zone, ...[...ids].filter((id) => !zone.includes(id))] : zone.filter((id) => !ids.has(id)),
  );
}

// A zone of its own at the end, holding the heads given, which leave any other zone; it may hold none.
export function addZone(drafts: ZoneDrafts, ids: ReadonlySet<string>): ZoneDrafts {
  return [...withoutHeads(drafts, ids), [...ids]];
}

// Zone `number` gone: its heads are left in no zone and the zones after it count one less.
export function removeZone(drafts: ZoneDrafts, number: number): ZoneDrafts {
  return drafts.filter((_, index) => index !== number - 1);
}

// The ids of the heads that stand in no zone.
export function unzoned(heads: Head[], zones: Zone[]): string[] {
  const zoned = new Set(zones.flatMap((zone) => zone.headIds));
  return heads.filter((head) => !zoned.has(head.id)).map((head) => head.id);
}

// The ids of the heads inside the box, as drawn on the map, with these two opposite corners. The box is a rectangle of
// the map's own (WGS 84), so a head is judged where it is seen.
export function headsInBox(heads: Head[], [lat1, lng1]: LatLng, [lat2, lng2]: LatLng): string[] {
  const [south, north] = [Math.min(lat1, lat2), Math.max(lat1, lat2)];
  const [west, east] = [Math.min(lng1, lng2), Math.max(lng1, lng2)];
  return heads
    .filter((head) => {
      const [lat, lng] = toLatLng([head.x, head.y]);
      return lat >= south && lat <= north && lng >= west && lng <= east;
    })
    .map((head) => head.id);
}
