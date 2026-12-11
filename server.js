require("dotenv").config();
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");
const express = require("express");
const session = require("express-session");
const multer = require("multer");

const db = require("./src/db");
const provider = require("./src/provider");
const { getCountryInfo } = require("./src/countries");
const botModule = require("./src/bot");

const PORT = Number(process.env.PORT || 8080);
const UPLOAD_DIR = path.join(__dirname, "public", "uploads");
fs.mkdirSync(UPLOAD_DIR, { recursive: true });

const storage = multer.diskStorage({
  destination: (_req, _file, cb) => cb(null, UPLOAD_DIR),
  filename: (_req, file, cb) => {
    const ext = path.extname(file.originalname || ".png").toLowerCase();
    cb(null, `svc_${Date.now()}_${Math.random().toString(36).slice(2, 8)}${ext}`);
  },
});
const upload = multer({ storage, limits: { fileSize: 2 * 1024 * 1024 } });

function verifyTelegramInitData(initData) {
  const botToken = (process.env.BOT_TOKEN || "").trim();
  if (!initData || !botToken) return null;
  try {
    const params = new URLSearchParams(initData);
    const receivedHash = params.get("hash") || "";
    if (!receivedHash) return null;
    params.delete("hash");
    const pairs = [];
    for (const [k, v] of [...params.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      pairs.push(`${k}=${v}`);
    }
    const secretKey = crypto.createHmac("sha256", "WebAppData").update(botToken).digest();
    const calcHash = crypto.createHmac("sha256", secretKey).update(pairs.join("\n")).digest("hex");
    if (!crypto.timingSafeEqual(Buffer.from(calcHash), Buffer.from(receivedHash))) return null;
    const userRaw = params.get("user");
    return userRaw ? JSON.parse(userRaw) : null;
  } catch {
    return null;
  }
}

async function main() {
  await db.initDB();
  const app = express();

  app.set("view engine", "ejs");
  app.set("views", path.join(__dirname, "views"));
  app.use(express.urlencoded({ extended: true }));
  app.use(express.json());
  app.use("/public", express.static(path.join(__dirname, "public")));
  app.use(
    session({
      secret: process.env.SESSION_SECRET || "otp_king_classic_secret_987",
      resave: false,
      saveUninitialized: false,
      cookie: { maxAge: 24 * 60 * 60 * 1000 },
    })
  );

  // Flash helper
  app.use((req, res, next) => {
    res.locals.flash = req.session.flash || null;
    delete req.session.flash;
    next();
  });

  function setFlash(req, type, msg) {
    req.session.flash = { type, msg };
  }

  function requireAdmin(req, res, next) {
    if (req.session && req.session.isAdmin) return next();
    return res.redirect("/admin/login");
  }

  // Root -> Admin Panel
  app.get("/", (_req, res) => res.redirect("/admin"));

  // ==========================================================================
  // ADMIN AUTH
  // ==========================================================================
  app.get("/admin/login", (req, res) => {
    if (req.session && req.session.isAdmin) return res.redirect("/admin");
    res.render("login", { error: null });
  });

  app.post("/admin/login", (req, res) => {
    const username = String(req.body.username || "").trim();
    const password = String(req.body.password || "").trim();
    const savedUser = db.getSetting("admin_username", "admin");
    const savedHash = db.getSetting("admin_password_hash", "");
    if (username === savedUser && db.hashPassword(password) === savedHash) {
      req.session.isAdmin = true;
      return res.redirect("/admin");
    }
    return res.render("login", { error: "Invalid username or password." });
  });

  app.get("/admin/logout", (req, res) => {
    req.session.destroy(() => res.redirect("/admin/login"));
  });

  // ==========================================================================
  // ADMIN PAGES
  // ==========================================================================
  app.get("/admin", requireAdmin, async (_req, res) => {
    const stats = db.getDashboardStats();
    const recentOrders = db.listOrders({ limit: 12 });
    const recentUsers = db.listUsers("").slice(0, 10);
    const providerProfile = await provider.getProfile();
    res.render("dashboard", {
      stats,
      recentOrders,
      recentUsers,
      providerProfile,
      formatPrice: db.formatPrice,
    });
  });

  app.get("/admin/users", requireAdmin, (req, res) => {
    const search = String(req.query.q || "").trim();
    const users = db.listUsers(search);
    res.render("users", { users, search, formatPrice: db.formatPrice });
  });

  app.post("/admin/users/balance", requireAdmin, async (req, res) => {
    const userId = String(req.body.user_id || "").trim();
    const amount = Number(req.body.amount);
    if (!userId || Number.isNaN(amount) || amount === 0) {
      setFlash(req, "danger", "Invalid user or amount.");
      return res.redirect("/admin/users");
    }
    const newBal = db.adjustUserBalance(userId, amount, "Admin Panel TopUp");
    setFlash(req, "success", `User ${userId} balance updated to ${db.formatPrice(newBal)}.`);

    const bot = botModule.getBot();
    if (bot) {
      try {
        await bot.api.sendMessage(
          Number(userId),
          `💰 <b>Balance Updated!</b>\n` +
            `Amount: <b>${amount > 0 ? "+" : ""}${db.formatPrice(amount)}</b>\n` +
            `New Balance: <b>${db.formatPrice(newBal)}</b>`,
          { parse_mode: "HTML" }
        );
      } catch {}
    }
    res.redirect("/admin/users");
  });

  app.post("/admin/users/ban", requireAdmin, (req, res) => {
    const userId = String(req.body.user_id || "").trim();
    const banned = req.body.banned === "1";
    db.setUserBanned(userId, banned);
    setFlash(req, "info", `User ${userId} ${banned ? "banned" : "unbanned"}.`);
    res.redirect("/admin/users");
  });

  app.get("/admin/orders", requireAdmin, (req, res) => {
    const status = String(req.query.status || "").trim();
    const search = String(req.query.q || "").trim();
    const userId = String(req.query.user_id || "").trim();
    const orders = db.listOrders({ status, search, userId, limit: 250 });
    res.render("orders", { orders, status, search, formatPrice: db.formatPrice });
  });

  app.get("/admin/services", requireAdmin, (_req, res) => {
    const services = db.listServices(false);
    res.render("services", {
      services,
      globalRatio: db.getSetting("global_ratio", "0.015"),
      currency: db.getSetting("currency", "USD"),
    });
  });

  app.post("/admin/services/add", requireAdmin, upload.single("logo_file"), (req, res) => {
    try {
      let logoUrl = String(req.body.logo_url || "").trim();
      if (req.file) {
        logoUrl = `/public/uploads/${req.file.filename}`;
      }
      db.addService({
        slug: req.body.slug,
        name: req.body.name,
        emoji: req.body.emoji || "📱",
        logo_url: logoUrl,
        ratio: req.body.ratio,
        sort_order: req.body.sort_order || 100,
        enabled: req.body.enabled === "1",
      });
      setFlash(req, "success", `Service "${req.body.name}" added successfully!`);
    } catch (err) {
      setFlash(req, "danger", `Could not add service: ${err.message}`);
    }
    res.redirect("/admin/services");
  });

  app.post("/admin/services/edit/:id", requireAdmin, upload.single("logo_file"), (req, res) => {
    const existing = db.getServiceById(req.params.id);
    if (!existing) {
      setFlash(req, "danger", "Service not found.");
      return res.redirect("/admin/services");
    }
    let logoUrl = String(req.body.logo_url || "").trim();
    if (req.file) {
      logoUrl = `/public/uploads/${req.file.filename}`;
    }
    db.updateService(req.params.id, {
      name: req.body.name,
      emoji: req.body.emoji || "📱",
      logo_url: logoUrl,
      ratio: req.body.ratio,
      sort_order: req.body.sort_order || 100,
      enabled: req.body.enabled === "1",
    });
    setFlash(req, "success", `Service "${req.body.name}" updated!`);
    res.redirect("/admin/services");
  });

  app.post("/admin/services/delete/:id", requireAdmin, (req, res) => {
    db.deleteService(req.params.id);
    setFlash(req, "info", "Service deleted.");
    res.redirect("/admin/services");
  });

  app.get("/admin/settings", requireAdmin, async (_req, res) => {
    const settings = db.getAllSettings();
    const providerProfile = await provider.getProfile();
    res.render("settings", { settings, providerProfile });
  });

  app.post("/admin/settings", requireAdmin, async (req, res) => {
    const fields = [
      "fivesim_api_key",
      "currency",
      "global_ratio",
      "force_channel",
      "channel_url",
      "support_username",
      "webapp_url",
      "topup_text",
    ];
    for (const f of fields) {
      if (req.body[f] !== undefined) {
        let val = String(req.body[f]).trim();
        if (f === "webapp_url") val = val.replace(/\/+$/, "");
        db.setSetting(f, val);
      }
    }

    const bot = botModule.getBot();
    const webappUrl = db.getSetting("webapp_url", "");
    if (bot && webappUrl) {
      bot.api
        .setChatMenuButton({
          menu_button: { type: "web_app", text: "👑 OTP KING", web_app: { url: `${webappUrl}/app` } },
        })
        .catch(() => {});
    }

    setFlash(req, "success", "Settings saved and applied live!");
    res.redirect("/admin/settings");
  });

  app.post("/admin/settings/password", requireAdmin, (req, res) => {
    const username = String(req.body.admin_username || "").trim();
    const newPass = String(req.body.new_password || "").trim();
    if (username) db.setSetting("admin_username", username);
    if (newPass) db.setSetting("admin_password_hash", db.hashPassword(newPass));
    setFlash(req, "success", "Admin login credentials updated!");
    res.redirect("/admin/settings");
  });

  // Admin JSON helper APIs
  app.get("/admin/api/catalog", requireAdmin, async (_req, res) => {
    try {
      const items = await provider.fetchProviderCatalog(true);
      res.json({ ok: true, items });
    } catch (err) {
      res.json({ ok: false, error: err.message });
    }
  });

  app.get("/admin/api/profile", requireAdmin, async (_req, res) => {
    const profile = await provider.getProfile();
    res.json(profile);
  });

  // ==========================================================================
  // TELEGRAM MINI APP (/app & /api/*)
  // ==========================================================================
  app.get("/app", (_req, res) => {
    res.sendFile(path.join(__dirname, "public", "webapp.html"));
  });

  async function authWebApp(req, res) {
    const initData = req.header("X-Telegram-Init-Data") || "";
    const tgUser = verifyTelegramInitData(initData);
    if (!tgUser || !tgUser.id) {
      res.status(401).json({ ok: false, error: "Please open this app inside Telegram bot." });
      return null;
    }
    const uid = String(tgUser.id);
    const bot = botModule.getBot();
    if (bot && !(await botModule.isUserJoined(bot, uid))) {
      res.status(403).json({
        ok: false,
        error: "not_joined",
        channel_url: db.getSetting("channel_url", "https://t.me/otpkingofficial"),
      });
      return null;
    }
    const fullName = [tgUser.first_name, tgUser.last_name].filter(Boolean).join(" ") || "User";
    db.upsertUser(uid, tgUser.username || "", fullName);
    const user = db.getUser(uid);
    if (user && user.is_banned) {
      res.status(403).json({ ok: false, error: "Account suspended." });
      return null;
    }
    return user;
  }

  app.get("/api/me", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const support = db.getSetting("support_username", "@otpkingofficial").replace(/^@/, "");
    res.json({
      ok: true,
      user_id: user.user_id,
      full_name: user.full_name,
      balance: Number(user.balance),
      balance_formatted: db.formatPrice(user.balance),
      support_url: `https://t.me/${support}`,
      topup_text: db.getSetting("topup_text", ""),
    });
  });

  app.get("/api/services", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const services = db.listServices(true);
    res.json({ ok: true, services });
  });

  app.get("/api/countries", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const slug = String(req.query.service || "").trim().toLowerCase();
    const sortMode = String(req.query.sort || "pop").trim().toLowerCase();
    const svc = db.getServiceBySlug(slug);
    if (!svc || !svc.enabled) return res.json({ ok: false, error: "Service unavailable" });

    const offers = provider.sortOffers(await provider.fetchServiceOffers(slug, svc.ratio), sortMode);
    res.json({
      ok: true,
      countries: offers.map((o) => ({
        ...o,
        price_formatted: db.formatPrice(o.price),
      })),
    });
  });

  app.post("/api/buy", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const slug = String(req.body.service || "").trim().toLowerCase();
    const country = String(req.body.country || "").trim().toLowerCase();
    const operator = String(req.body.operator || "").trim().toLowerCase();

    const svc = db.getServiceBySlug(slug);
    if (!svc || !svc.enabled) return res.json({ ok: false, error: "Service disabled" });

    const offers = await provider.fetchServiceOffers(slug, svc.ratio);
    const offer = offers.find((o) => o.country === country && o.operator === operator);
    if (!offer) return res.json({ ok: false, error: "Out of stock, refresh karein." });

    if (Number(user.balance) < offer.price) {
      return res.json({
        ok: false,
        error: `Balance kam hai! Required: ${db.formatPrice(offer.price)}, Balance: ${db.formatPrice(user.balance)}`,
      });
    }

    const bought = await provider.buyActivation(country, operator, slug);
    if (!bought.ok) return res.json({ ok: false, error: bought.error });

    const orderId = String(bought.data.id);
    const phone = String(bought.data.phone);
    const newBal = db.adjustUserBalance(user.user_id, -offer.price, `Buy ${svc.name} (${country})`);
    db.createOrder({
      order_id: orderId,
      user_id: user.user_id,
      service_slug: slug,
      service_name: svc.name,
      country,
      operator,
      phone,
      provider_cost: offer.raw_cost,
      sell_price: offer.price,
    });

    const cInfo = getCountryInfo(country);
    const bot = botModule.getBot();
    if (bot) {
      bot.api
        .sendMessage(
          Number(user.user_id),
          `✅ <b>Number Purchased!</b>\n\n` +
            `🆔 Order ID: <code>${orderId}</code>\n` +
            `${svc.emoji || "📱"} Service: <b>${botModule.escapeHtml(svc.name)}</b>\n` +
            `${cInfo.flag} Country: <b>${botModule.escapeHtml(cInfo.name)}</b>\n` +
            `📱 Phone: <code>${botModule.escapeHtml(phone)}</code>\n` +
            `💸 Cost: <b>${db.formatPrice(offer.price)}</b>`,
          { parse_mode: "HTML", reply_markup: botModule.orderActionKeyboard(orderId) }
        )
        .catch(() => {});
    }

    botModule.startOtpPolling(Number(user.user_id), orderId);

    res.json({
      ok: true,
      balance_formatted: db.formatPrice(newBal),
      order: {
        order_id: orderId,
        service_name: svc.name,
        country_name: cInfo.name,
        phone,
        status: "PENDING",
        sms_code: "",
      },
    });
  });

  app.get("/api/order/:id", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const rec = db.getOrder(req.params.id);
    if (!rec || String(rec.user_id) !== String(user.user_id)) {
      return res.status(404).json({ ok: false, error: "Order not found" });
    }
    if (rec.status === "PENDING") {
      const data = await provider.checkOrder(rec.order_id);
      if (data) {
        const smsList = Array.isArray(data.sms) ? data.sms : [];
        const st = String(data.status || "").toUpperCase();
        if (smsList.length > 0) {
          const latest = smsList[smsList.length - 1];
          const code = String(latest.code || latest.text || "N/A");
          db.updateOrderReceived(rec.order_id, code, String(latest.text || code));
          await provider.finishOrder(rec.order_id);
          rec.status = "RECEIVED";
          rec.sms_code = code;
        } else if (["CANCELED", "TIMEOUT", "BANNED"].includes(st)) {
          db.refundOrderOnce(rec.order_id, st);
          rec.status = st;
        }
      }
    }
    const freshUser = db.getUser(user.user_id);
    const cInfo = getCountryInfo(rec.country);
    res.json({
      ok: true,
      balance_formatted: db.formatPrice(freshUser ? freshUser.balance : 0),
      order: {
        order_id: rec.order_id,
        service_name: rec.service_name,
        country_name: cInfo.name,
        phone: rec.phone,
        status: rec.status,
        sms_code: rec.sms_code,
      },
    });
  });

  app.post("/api/cancel/:id", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const rec = db.getOrder(req.params.id);
    if (!rec || String(rec.user_id) !== String(user.user_id) || rec.status !== "PENDING") {
      return res.json({ ok: false, error: "Order already closed" });
    }
    await provider.cancelOrder(rec.order_id);
    db.refundOrderOnce(rec.order_id, "CANCELED");
    const freshUser = db.getUser(user.user_id);
    res.json({ ok: true, balance_formatted: db.formatPrice(freshUser ? freshUser.balance : 0) });
  });

  app.get("/api/orders", async (req, res) => {
    const user = await authWebApp(req, res);
    if (!user) return;
    const rows = db.listOrders({ userId: user.user_id, limit: 20 });
    res.json({
      ok: true,
      orders: rows.map((r) => ({
        order_id: r.order_id,
        service_name: r.service_name,
        country_name: getCountryInfo(r.country).name,
        phone: r.phone,
        status: r.status,
        sms_code: r.sms_code,
      })),
    });
  });

  app.listen(PORT, "0.0.0.0", () => {
    console.log(`[Server] OTP KING running on http://0.0.0.0:${PORT} (Admin: /admin | Mini App: /app)`);
  });

  await botModule.startBot();
}

main().catch((err) => {
  console.error("Fatal startup error:", err);
  process.exit(1);
});
