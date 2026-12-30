const BASE_PATH = "assets/data/country-geography";
const cache = new Map();

async function fetchJson(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Geography data unavailable (${response.status}).`);
  }
  return response.json();
}

function cachedJson(path) {
  if (!cache.has(path)) {
    cache.set(path, fetchJson(path).catch(error => {
      cache.delete(path);
      throw error;
    }));
  }
  return cache.get(path);
}

export function loadCountryGeographyIndex() {
  return cachedJson(`${BASE_PATH}/index.json`);
}

export async function loadCountryGeography(code) {
  const normalized = String(code || "").toUpperCase();
  if (!normalized) throw new Error("Country code is required.");
  return cachedJson(`${BASE_PATH}/${normalized}.json`);
}
