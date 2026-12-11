const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const initSqlJs = require("sql.js");

const DATA_DIR = path.join(__dirname, "..", "data");
const DB_FILE = path.join(DATA_DIR, "otp_king.db");

let db = null;

function hashPassword(password) {
  return crypto.createHash("sha256").update(`otpking_salt::${password}`).digest("hex");
}

function persist() {
  if (!db) return;
  fs.mkdirSync(DATA_DIR, { recursive: true });
  const data = db.export();
  fs.writeFileSync(DB_FILE, Buffer.from(data));
}

function queryAll(sql, params = []) {
  const stmt = db.prepare(sql);
  stmt.bind(params);
  const rows = [];
  while (stmt.step()) {
    rows.push(stmt.getAsObject());
  }
  stmt.free();
  return rows;
}

function queryOne(sql, params = []) {
  const rows = queryAll(sql, params);
  return rows.length > 0 ? rows[0] : null;
}

function run(sql, params = []) {
  db.run(sql, params);
  persist();
}

async function initDB() {
  const SQL = await initSqlJs();
  fs.mkdirSync(DATA_DIR, { recursive: true });
  if (fs.existsSync(DB_FILE)) {
    const fileBuffer = fs.readFileSync(DB_FILE);
    db = new SQL.Database(fileBuffer);
  } else {
    db = new SQL.Database();
  }

  db.run(`
    CREATE TABLE IF NOT EXISTS settings (
      key TEXT PRIMARY KEY,
      value TEXT
    );
    CREATE TABLE IF NOT EXISTS users (
      user_id TEXT PRIMARY KEY,
      username TEXT DEFAULT '',
      full_name TEXT DEFAULT '',
      balance REAL DEFAULT 0,
      is_banned INTEGER DEFAULT 0,
      joined_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS services (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      slug TEXT UNIQUE NOT NULL,
      name TEXT NOT NULL,
      emoji TEXT DEFAULT '📱',
      logo_url TEXT DEFAULT '',
      ratio REAL DEFAULT NULL,
      sort_order INTEGER DEFAULT 100,
      enabled INTEGER DEFAULT 1,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS orders (
      order_id TEXT PRIMARY KEY,
      user_id TEXT NOT NULL,
      service_slug TEXT NOT NULL,
      service_name TEXT NOT NULL,
      country TEXT NOT NULL,
      operator TEXT NOT NULL,
      phone TEXT NOT NULL,
      provider_cost REAL DEFAULT 0,
      sell_price REAL NOT NULL,
      status TEXT NOT NULL,
      sms_code TEXT DEFAULT '',
      sms_text TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS balance_logs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      user_id TEXT NOT NULL,
      amount REAL NOT NULL,
      reason TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
  `);

  const railwayDomain = (process.env.RAILWAY_PUBLIC_DOMAIN || "").trim();
  const defaultWebapp = (
    process.env.WEBAPP_URL ||
    (railwayDomain ? `https://${railwayDomain}` : "")
  ).trim().replace(/\/+$/, "");

  const defaults = {
    fivesim_api_key: (process.env.FIVESIM_API_KEY || "").trim(),
    force_channel: (process.env.FORCE_CHANNEL || "@otpkingofficial").trim(),
    channel_url: (process.env.CHANNEL_URL || "https://t.me/otpkingofficial").trim(),
    support_username: (process.env.SUPPORT_USERNAME || "@otpkingofficial").trim(),
    currency: (process.env.CURRENCY || "USD").trim(),
    global_ratio: (process.env.PRICE_MULTIPLIER || "0.015").trim(),
    webapp_url: defaultWebapp,
    topup_text:
      "• JazzCash / EasyPaisa / Bank / USDT\n• Payment screenshot aur apna User ID admin ko bhejein.\n• Balance foran add kar diya jayega!",
    admin_username: (process.env.ADMIN_USER || "admin").trim(),
    admin_password_hash: hashPassword((process.env.ADMIN_PASS || "admin123").trim()),
  };

  for (const [k, v] of Object.entries(defaults)) {
    const exists = queryOne("SELECT key FROM settings WHERE key = ?", [k]);
    if (!exists) {
      db.run("INSERT INTO settings (key, value) VALUES (?, ?)", [k, v]);
    }
  }

  // Always sync RAILWAY_PUBLIC_DOMAIN if webapp_url is empty
  if (defaultWebapp && !getSetting("webapp_url")) {
    setSetting("webapp_url", defaultWebapp);
  }

  persist();
}

function getSetting(key, fallback = "") {
  const row = queryOne("SELECT value FROM settings WHERE key = ?", [key]);
  return row && row.value !== null && row.value !== undefined ? String(row.value) : fallback;
}

function setSetting(key, value) {
  run(
    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
    [key, String(value ?? "")]
  );
}

function getAllSettings() {
  const rows = queryAll("SELECT key, value FROM settings");
  const out = {};
  for (const r of rows) out[r.key] = r.value;
  return out;
}

function formatPrice(amount) {
  const cur = getSetting("currency", "USD").toUpperCase();
  const num = Number(amount || 0).toFixed(2);
  return cur === "USD" ? `$${num}` : `${num} ${cur}`;
}

function calcSellPrice(providerCost, serviceRatio = null) {
  const globalRatio = parseFloat(getSetting("global_ratio", "0.015")) || 0.015;
  const ratio = serviceRatio !== null && serviceRatio !== "" && !Number.isNaN(Number(serviceRatio))
    ? Number(serviceRatio)
    : globalRatio;
  return Math.max(0.01, Math.round(Number(providerCost || 0) * ratio * 100) / 100);
}

// --- Users ---
function upsertUser(userId, username, fullName) {
  const uid = String(userId);
  const now = new Date().toISOString();
  const existing = queryOne("SELECT user_id FROM users WHERE user_id = ?", [uid]);
  if (existing) {
    run("UPDATE users SET username = ?, full_name = ? WHERE user_id = ?", [
      username || "",
      fullName || "User",
      uid,
    ]);
  } else {
    run(
      "INSERT INTO users (user_id, username, full_name, balance, is_banned, joined_at) VALUES (?, ?, ?, 0, 0, ?)",
      [uid, username || "", fullName || "User", now]
    );
  }
}

function getUser(userId) {
  return queryOne("SELECT * FROM users WHERE user_id = ?", [String(userId)]);
}

function listUsers(search = "") {
  if (search) {
    const q = `%${search.trim()}%`;
    return queryAll(
      `SELECT u.*, (SELECT COUNT(*) FROM orders o WHERE o.user_id = u.user_id) AS order_count
       FROM users u
       WHERE u.user_id LIKE ? OR u.username LIKE ? OR u.full_name LIKE ?
       ORDER BY u.joined_at DESC`,
      [q, q, q]
    );
  }
  return queryAll(
    `SELECT u.*, (SELECT COUNT(*) FROM orders o WHERE o.user_id = u.user_id) AS order_count
     FROM users u
     ORDER BY u.joined_at DESC`
  );
}

function adjustUserBalance(userId, delta, reason = "Admin update") {
  const uid = String(userId);
  const amt = Math.round(Number(delta) * 100) / 100;
  db.run("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", [amt, uid]);
  db.run(
    "INSERT INTO balance_logs (user_id, amount, reason, created_at) VALUES (?, ?, ?, ?)",
    [uid, amt, reason, new Date().toISOString()]
  );
  persist();
  const u = getUser(uid);
  return u ? Number(u.balance) : 0;
}

function setUserBanned(userId, banned) {
  run("UPDATE users SET is_banned = ? WHERE user_id = ?", [banned ? 1 : 0, String(userId)]);
}

// --- Services ---
function listServices(onlyEnabled = false) {
  const where = onlyEnabled ? "WHERE enabled = 1" : "";
  return queryAll(`SELECT * FROM services ${where} ORDER BY sort_order ASC, id ASC`);
}

function getServiceBySlug(slug) {
  return queryOne("SELECT * FROM services WHERE slug = ?", [String(slug).toLowerCase()]);
}

function getServiceById(id) {
  return queryOne("SELECT * FROM services WHERE id = ?", [Number(id)]);
}

function addService({ slug, name, emoji, logo_url, ratio, sort_order, enabled }) {
  const cleanSlug = String(slug).trim().toLowerCase();
  const cleanRatio = ratio === "" || ratio === null || ratio === undefined ? null : Number(ratio);
  run(
    `INSERT INTO services (slug, name, emoji, logo_url, ratio, sort_order, enabled, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
    [
      cleanSlug,
      String(name).trim(),
      (emoji || "📱").trim(),
      (logo_url || "").trim(),
      cleanRatio,
      Number(sort_order || 100),
      enabled ? 1 : 0,
      new Date().toISOString(),
    ]
  );
}

function updateService(id, { name, emoji, logo_url, ratio, sort_order, enabled }) {
  const cleanRatio = ratio === "" || ratio === null || ratio === undefined ? null : Number(ratio);
  run(
    `UPDATE services
     SET name = ?, emoji = ?, logo_url = ?, ratio = ?, sort_order = ?, enabled = ?
     WHERE id = ?`,
    [
      String(name).trim(),
      (emoji || "📱").trim(),
      (logo_url || "").trim(),
      cleanRatio,
      Number(sort_order || 100),
      enabled ? 1 : 0,
      Number(id),
    ]
  );
}

function deleteService(id) {
  run("DELETE FROM services WHERE id = ?", [Number(id)]);
}

// --- Orders ---
function createOrder({
  order_id,
  user_id,
  service_slug,
  service_name,
  country,
  operator,
  phone,
  provider_cost,
  sell_price,
}) {
  run(
    `INSERT OR REPLACE INTO orders
     (order_id, user_id, service_slug, service_name, country, operator, phone, provider_cost, sell_price, status, sms_code, sms_text, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', '', '', ?)`,
    [
      String(order_id),
      String(user_id),
      service_slug,
      service_name,
      country,
      operator,
      phone,
      Number(provider_cost || 0),
      Number(sell_price || 0),
      new Date().toISOString(),
    ]
  );
}

function getOrder(orderId) {
  return queryOne("SELECT * FROM orders WHERE order_id = ?", [String(orderId)]);
}

function updateOrderReceived(orderId, code, text) {
  run("UPDATE orders SET status = 'RECEIVED', sms_code = ?, sms_text = ? WHERE order_id = ?", [
    String(code || ""),
    String(text || ""),
    String(orderId),
  ]);
}

function refundOrderOnce(orderId, newStatus = "CANCELED") {
  const rec = getOrder(orderId);
  if (!rec || rec.status !== "PENDING") return { refunded: false, amount: 0 };
  const amount = Number(rec.sell_price || 0);
  db.run("UPDATE orders SET status = ? WHERE order_id = ? AND status = 'PENDING'", [
    newStatus,
    String(orderId),
  ]);
  db.run("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", [
    amount,
    String(rec.user_id),
  ]);
  db.run(
    "INSERT INTO balance_logs (user_id, amount, reason, created_at) VALUES (?, ?, ?, ?)",
    [String(rec.user_id), amount, `Auto-refund Order #${orderId} (${newStatus})`, new Date().toISOString()]
  );
  persist();
  return { refunded: true, amount };
}

function listOrders({ status = "", search = "", userId = "", limit = 200 } = {}) {
  const clauses = [];
  const params = [];
  if (status) {
    clauses.push("o.status = ?");
    params.push(status);
  }
  if (userId) {
    clauses.push("o.user_id = ?");
    params.push(String(userId));
  }
  if (search) {
    const q = `%${search.trim()}%`;
    clauses.push("(o.order_id LIKE ? OR o.phone LIKE ? OR o.user_id LIKE ? OR o.service_name LIKE ? OR o.sms_code LIKE ?)");
    params.push(q, q, q, q, q);
  }
  const where = clauses.length ? `WHERE ${clauses.join(" AND ")}` : "";
  params.push(Number(limit));
  return queryAll(
    `SELECT o.*, u.username, u.full_name
     FROM orders o
     LEFT JOIN users u ON u.user_id = o.user_id
     ${where}
     ORDER BY o.created_at DESC
     LIMIT ?`,
    params
  );
}

function getDashboardStats() {
  const users = queryOne("SELECT COUNT(*) AS c, COALESCE(SUM(balance), 0) AS bal FROM users") || { c: 0, bal: 0 };
  const orders = queryOne(
    `SELECT
       COUNT(*) AS total,
       SUM(CASE WHEN status = 'RECEIVED' THEN 1 ELSE 0 END) AS received,
       SUM(CASE WHEN status = 'PENDING' THEN 1 ELSE 0 END) AS pending,
       COALESCE(SUM(CASE WHEN status = 'RECEIVED' THEN sell_price ELSE 0 END), 0) AS revenue
     FROM orders`
  ) || { total: 0, received: 0, pending: 0, revenue: 0 };
  const services = queryOne("SELECT COUNT(*) AS total, SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS active FROM services") || {
    total: 0,
    active: 0,
  };
  return {
    totalUsers: Number(users.c || 0),
    totalUserBalance: Number(users.bal || 0),
    totalOrders: Number(orders.total || 0),
    receivedOrders: Number(orders.received || 0),
    pendingOrders: Number(orders.pending || 0),
    totalRevenue: Number(orders.revenue || 0),
    totalServices: Number(services.total || 0),
    activeServices: Number(services.active || 0),
  };
}

module.exports = {
  initDB,
  hashPassword,
  getSetting,
  setSetting,
  getAllSettings,
  formatPrice,
  calcSellPrice,
  upsertUser,
  getUser,
  listUsers,
  adjustUserBalance,
  setUserBanned,
  listServices,
  getServiceBySlug,
  getServiceById,
  addService,
  updateService,
  deleteService,
  createOrder,
  getOrder,
  updateOrderReceived,
  refundOrderOnce,
  listOrders,
  getDashboardStats,
};
