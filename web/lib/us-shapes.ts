// State outlines for the SVG maps, from the pre-projected us-atlas Albers
// USA file (975x610 box, Alaska and Hawaii inset).

import { geoAlbersUsa, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import statesTopology from "us-atlas/states-albers-10m.json";
import { STATE_BY_FIPS } from "./states";

export const MAP_WIDTH = 975;
export const MAP_HEIGHT = 610;

// Reproduces the file's projection, so points given as longitude/latitude
// (company headquarters) land on the same canvas.
export const projection = geoAlbersUsa().scale(1300).translate([487.5, 305]);

const path = geoPath();
const topology = statesTopology as unknown as Topology<{
  states: GeometryCollection<{ name: string }>;
}>;

export interface StateShape {
  code: string;
  name: string;
  d: string;
  cx: number;
  cy: number;
}

export const STATE_SHAPES: StateShape[] = feature(
  topology,
  topology.objects.states,
).features.flatMap((f) => {
  const info = STATE_BY_FIPS[String(f.id)];
  const d = path(f);
  if (!info || !d) return [];
  const [cx, cy] = path.centroid(f);
  return [{ ...info, d, cx, cy }];
});

export const STATE_CENTROID: Record<string, [number, number]> =
  Object.fromEntries(STATE_SHAPES.map((s) => [s.code, [s.cx, s.cy]]));
