// Shared geo -> world-space projection for the corridor view.
// Both App (camera framing) and Map3D (scene layout) use this so the two
// always agree on where a lon/lat lands.

export const WORLD_WIDTH = 2600; // world units the corridor's longitude span maps to

export function makeProjection(bounds) {
  if (
    !bounds ||
    bounds.min_lon == null ||
    bounds.max_lon == null ||
    bounds.min_lat == null ||
    bounds.max_lat == null
  ) {
    return null;
  }

  const { min_lon, max_lon, min_lat, max_lat } = bounds;
  const cLon = (min_lon + max_lon) / 2;
  const cLat = (min_lat + max_lat) / 2;
  const spanLon = Math.max(max_lon - min_lon, 1e-6);
  const spanLat = Math.max(max_lat - min_lat, 1e-6);
  const scale = WORLD_WIDTH / spanLon;
  const cosLat = Math.cos((cLat * Math.PI) / 180); // lon degrees are shorter this far north

  const to3D = (lon, lat) => [
    (lon - cLon) * scale * cosLat,
    0,
    -(lat - cLat) * scale,
  ];

  return {
    to3D,
    scale,
    cLon,
    cLat,
    halfW: (spanLon / 2) * scale * cosLat,
    halfD: (spanLat / 2) * scale,
  };
}
