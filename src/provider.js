const db = require("./db");
const { getCountryInfo, POPULAR_COUNTRIES } = require("./countries");

const BASE_URL = "https://5sim.net/v1";

let catalogCache = { ts: 0, items: [] };
const pricesCache = new Map();

function getApiKey() {
  return db.getSetting("fivesim_api_key", "").trim();
}

function authHeaders() {
  return {
    Authorization: `Bearer ${getApiKey()}`,
    Accept: "application/json",
  };
}

async function fetchProviderCatalog(forceRefresh = false) {
  const now = Date.now();
  if (!forceRefresh && catalogCache.items.length && now - catalogCache.ts < 600_000) {
    return catalogCache.items;
  }
  const resp = await fetch(`${BASE_URL}/guest/products/any/any`, {
    headers: { Accept: "application/json" },
    signal: AbortSignal.timeout(15000),
  });
  if (!resp.ok) throw new Error(`Catalog fetch failed (${resp.status})`);
  const data = await resp.json();
  const items = [];
  for (const [slug, info] of Object.entries(data || {})) {
    if (!info || typeof info !== "object") continue;
    const qty = Number(info.Qty || 0);
    const price = Number(info.Price || 0);
    if (qty <= 0) continue;
    items.push({
      slug,
      name: slug.charAt(0).toUpperCase() + slug.slice(1),
      qty,
      provider_price: price,
    });
  }
  items.sort((a, b) => b.qty - a.qty);
  catalogCache = { ts: now, items };
  return items;
}

async function fetchServiceOffers(serviceSlug, serviceRatio = null) {
  const now = Date.now();
  const cacheKey = serviceSlug.toLowerCase();
  let rawOffers = null;

  const cached = pricesCache.get(cacheKey);
  if (cached && now - cached.ts < 90_000) {
    rawOffers = cached.offers;
  } else {
    const resp = await fetch(`${BASE_URL}/guest/prices?product=${encodeURIComponent(cacheKey)}`, {
      headers: { Accept: "application/json" },
      signal: AbortSignal.timeout(15000),
    });
    if (!resp.ok) return [];
    const data = await resp.json();
    let productMap = {};
    if (data && typeof data === "object") {
      if (data[cacheKey] && typeof data[cacheKey] === "object") {
        productMap = data[cacheKey];
      } else {
        const vals = Object.values(data);
        if (vals.length === 1 && vals[0] && typeof vals[0] === "object") {
          productMap = vals[0];
        }
      }
    }

    rawOffers = [];
    for (const [country, operators] of Object.entries(productMap)) {
      if (!operators || typeof operators !== "object") continue;
      let best = null;
      let totalCount = 0;
      for (const [opName, info] of Object.entries(operators)) {
        if (!info || typeof info !== "object") continue;
        const count = Number(info.count || 0);
        const cost = Number(info.cost || 0);
        if (count <= 0 || cost <= 0) continue;
        totalCount += count;
        if (!best || cost < best.raw_cost) {
          const meta = getCountryInfo(country);
          best = {
            country,
            country_name: meta.name,
            flag: meta.flag,
            flag_url: meta.flag_url,
            operator: opName,
            raw_cost: cost,
            count,
          };
        }
      }
      if (best) {
        best.total_count = totalCount;
        rawOffers.push(best);
      }
    }
    pricesCache.set(cacheKey, { ts: now, offers: rawOffers });
  }

  return rawOffers.map((o) => ({
    ...o,
    price: db.calcSellPrice(o.raw_cost, serviceRatio),
  }));
}

function sortOffers(offers, mode = "pop") {
  const list = [...offers];
  if (mode === "cheap") {
    return list.sort((a, b) => a.price - b.price || b.total_count - a.total_count);
  }
  return list.sort((a, b) => {
    const ia = POPULAR_COUNTRIES.indexOf(a.country);
    const ib = POPULAR_COUNTRIES.indexOf(b.country);
    const ra = ia === -1 ? 999 : ia;
    const rb = ib === -1 ? 999 : ib;
    if (ra !== rb) return ra - rb;
    return a.price - b.price;
  });
}

async function buyActivation(country, operator, serviceSlug) {
  const key = getApiKey();
  if (!key || key === "YOUR_5SIM_API_KEY_HERE") {
    return { ok: false, error: "Service provider API key is not configured." };
  }
  try {
    const url = `${BASE_URL}/user/buy/activation/${encodeURIComponent(country)}/${encodeURIComponent(operator)}/${encodeURIComponent(serviceSlug)}`;
    const resp = await fetch(url, {
      headers: authHeaders(),
      signal: AbortSignal.timeout(20000),
    });
    const text = await resp.text();
    if (!resp.ok) {
      return { ok: false, error: `Provider error (${resp.status}): ${text.slice(0, 140)}` };
    }
    return { ok: true, data: JSON.parse(text) };
  } catch (err) {
    return { ok: false, error: `Network error: ${err.message}` };
  }
}

async function checkOrder(orderId) {
  const key = getApiKey();
  if (!key) return null;
  try {
    const resp = await fetch(`${BASE_URL}/user/check/${encodeURIComponent(orderId)}`, {
      headers: authHeaders(),
      signal: AbortSignal.timeout(15000),
    });
    if (!resp.ok) return null;
    return await resp.json();
  } catch {
    return null;
  }
}

async function cancelOrder(orderId) {
  const key = getApiKey();
  if (!key) return false;
  try {
    const resp = await fetch(`${BASE_URL}/user/cancel/${encodeURIComponent(orderId)}`, {
      headers: authHeaders(),
      signal: AbortSignal.timeout(15000),
    });
    return resp.ok;
  } catch {
    return false;
  }
}

async function finishOrder(orderId) {
  const key = getApiKey();
  if (!key) return false;
  try {
    const resp = await fetch(`${BASE_URL}/user/finish/${encodeURIComponent(orderId)}`, {
      headers: authHeaders(),
      signal: AbortSignal.timeout(15000),
    });
    return resp.ok;
  } catch {
    return false;
  }
}

async function getProfile(customApiKey = null) {
  const key = (customApiKey !== null ? customApiKey : getApiKey()).trim();
  if (!key || key === "YOUR_5SIM_API_KEY_HERE") {
    return { ok: false, error: "API Key not set" };
  }
  try {
    const resp = await fetch(`${BASE_URL}/user/profile`, {
      headers: { Authorization: `Bearer ${key}`, Accept: "application/json" },
      signal: AbortSignal.timeout(15000),
    });
    if (!resp.ok) {
      return { ok: false, error: `HTTP ${resp.status}` };
    }
    const data = await resp.json();
    return { ok: true, data };
  } catch (err) {
    return { ok: false, error: err.message };
  }
}

module.exports = {
  fetchProviderCatalog,
  fetchServiceOffers,
  sortOffers,
  buyActivation,
  checkOrder,
  cancelOrder,
  finishOrder,
  getProfile,
};
