const { Bot, InlineKeyboard, Keyboard } = require("grammy");
const db = require("./db");
const provider = require("./provider");
const { getCountryInfo } = require("./countries");

const SERVICES_PER_PAGE = 10;
const COUNTRIES_PER_PAGE = 10;

let botInstance = null;
const userSearchState = new Map(); // userId -> { type: 'country', serviceSlug }

function escapeHtml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function mainMenuKeyboard() {
  return new Keyboard()
    .text("📱 Services")
    .text("💳 TopUp")
    .text("⚙️ Settings")
    .resized()
    .persistent();
}

function forceJoinKeyboard() {
  const channelUrl = db.getSetting("channel_url", "https://t.me/otpkingofficial");
  return new InlineKeyboard()
    .url("📢 Join Official Channel", channelUrl)
    .row()
    .text("✅ I Joined — Verify", "verify_join");
}

async function isUserJoined(bot, userId) {
  const channel = db.getSetting("force_channel", "").trim();
  if (!channel) return true;
  try {
    const member = await bot.api.getChatMember(channel, Number(userId));
    if (["member", "administrator", "creator"].includes(member.status)) return true;
    if (member.status === "restricted" && member.is_member) return true;
    return false;
  } catch (err) {
    console.error(`[ForceJoin] Check failed for ${userId} in ${channel}:`, err.message);
    return false;
  }
}

async function requireAccess(ctx) {
  const from = ctx.from;
  if (!from) return false;
  const user = db.getUser(from.id);
  if (user && user.is_banned) {
    if (ctx.callbackQuery) {
      await ctx.answerCallbackQuery({ text: "🚫 Your account is suspended.", show_alert: true });
    } else {
      await ctx.reply("🚫 Your account has been suspended by admin.");
    }
    return false;
  }

  const joined = await isUserJoined(ctx.api ? { api: ctx.api } : botInstance, from.id);
  if (joined) return true;

  const channel = db.getSetting("force_channel", "@otpkingofficial");
  const text =
    `🔒 <b>Channel Join Required — OTP KING</b>\n\n` +
    `Bot start karne ke liye pehle hamara official channel join karna lazmi hai:\n` +
    `📢 ${escapeHtml(channel)}\n\n` +
    `Join karne ke baad neeche <b>✅ I Joined — Verify</b> button par click karein.`;

  if (ctx.callbackQuery) {
    await ctx.answerCallbackQuery({ text: "❌ Pehle channel join karein!", show_alert: true });
    try {
      await ctx.editMessageText(text, { parse_mode: "HTML", reply_markup: forceJoinKeyboard() });
    } catch {
      await ctx.reply(text, { parse_mode: "HTML", reply_markup: forceJoinKeyboard() });
    }
  } else {
    await ctx.reply(text, { parse_mode: "HTML", reply_markup: forceJoinKeyboard() });
  }
  return false;
}

function buildServicesKeyboard(services, page = 0) {
  const kb = new InlineKeyboard();
  const webappUrl = db.getSetting("webapp_url", "").trim();
  if (webappUrl) {
    kb.webApp("🚀 Open OTP KING App", `${webappUrl}/app`).row();
  }

  const totalPages = Math.max(1, Math.ceil(services.length / SERVICES_PER_PAGE));
  const p = Math.max(0, Math.min(page, totalPages - 1));
  const chunk = services.slice(p * SERVICES_PER_PAGE, (p + 1) * SERVICES_PER_PAGE);

  for (const s of chunk) {
    kb.text(`${s.emoji || "📱"} ${s.name}`, `svc:${s.slug}:pop:0`).row();
  }

  if (totalPages > 1) {
    if (p > 0) kb.text("⬅️ Prev", `svcs:${p - 1}`);
    kb.text(`📄 ${p + 1}/${totalPages}`, "noop");
    if (p < totalPages - 1) kb.text("Next ➡️", `svcs:${p + 1}`);
    kb.row();
  }
  return kb;
}

function buildCountriesKeyboard(serviceSlug, offers, sortMode = "pop", page = 0) {
  const ordered = provider.sortOffers(offers, sortMode);
  const totalPages = Math.max(1, Math.ceil(ordered.length / COUNTRIES_PER_PAGE));
  const p = Math.max(0, Math.min(page, totalPages - 1));
  const chunk = ordered.slice(p * COUNTRIES_PER_PAGE, (p + 1) * COUNTRIES_PER_PAGE);

  const kb = new InlineKeyboard()
    .text("🔍 Find Country", `findc:${serviceSlug}`)
    .text(
      sortMode === "pop" ? "💰 Cheapest" : "⭐ Popular",
      `svc:${serviceSlug}:${sortMode === "pop" ? "cheap" : "pop"}:0`
    )
    .row();

  for (const o of chunk) {
    const label = `${o.flag} ${o.country_name}  •  ${db.formatPrice(o.price)}  (${o.total_count})`;
    kb.text(label, `buy:${serviceSlug}:${o.country}:${o.operator}`).row();
  }

  if (totalPages > 1) {
    if (p > 0) kb.text("⬅️ Prev", `svc:${serviceSlug}:${sortMode}:${p - 1}`);
    kb.text(`📄 ${p + 1}/${totalPages}`, "noop");
    if (p < totalPages - 1) kb.text("Next ➡️", `svc:${serviceSlug}:${sortMode}:${p + 1}`);
    kb.row();
  }
  kb.text("🔙 Back to Services", "svcs:0");
  return kb;
}

function orderActionKeyboard(orderId) {
  return new InlineKeyboard()
    .text("🔄 Check OTP", `chk:${orderId}`)
    .text("❌ Cancel & Refund", `can:${orderId}`);
}

function startOtpPolling(chatId, orderId) {
  let attempts = 0;
  const timer = setInterval(async () => {
    attempts += 1;
    const rec = db.getOrder(orderId);
    if (!rec || rec.status !== "PENDING" || attempts > 180) {
      clearInterval(timer);
      return;
    }

    const data = await provider.checkOrder(orderId);
    if (!data) return;

    const status = String(data.status || "").toUpperCase();
    const smsList = Array.isArray(data.sms) ? data.sms : [];

    if (smsList.length > 0) {
      clearInterval(timer);
      const latest = smsList[smsList.length - 1];
      const code = String(latest.code || latest.text || "N/A");
      const fullText = String(latest.text || code);
      db.updateOrderReceived(orderId, code, fullText);
      await provider.finishOrder(orderId);
      if (botInstance) {
        try {
          await botInstance.api.sendMessage(
            chatId,
            `🎉 <b>OTP Received!</b>\n\n` +
              `📱 Number: <code>${escapeHtml(rec.phone)}</code>\n` +
              `📲 Service: <b>${escapeHtml(rec.service_name)}</b>\n` +
              `🔑 Code: <code>${escapeHtml(code)}</code>\n` +
              `💬 SMS: <i>${escapeHtml(fullText)}</i>`,
            { parse_mode: "HTML" }
          );
        } catch {}
      }
      return;
    }

    if (["CANCELED", "TIMEOUT", "BANNED"].includes(status)) {
      clearInterval(timer);
      const { refunded, amount } = db.refundOrderOnce(orderId, status);
      if (refunded && botInstance) {
        try {
          await botInstance.api.sendMessage(
            chatId,
            `⏱ <b>Order #${orderId} ${status}</b>\n\n` +
              `OTP receive nahi hua. Aapke wallet mai <b>${db.formatPrice(amount)}</b> auto-refund kar diye gaye hain.`,
            { parse_mode: "HTML" }
          );
        } catch {}
      }
    }
  }, 5000);
}

async function sendServicesScreen(ctx) {
  const services = db.listServices(true);
  if (services.length === 0) {
    const webappUrl = db.getSetting("webapp_url", "").trim();
    const kb = webappUrl ? new InlineKeyboard().webApp("🚀 Open OTP KING App", `${webappUrl}/app`) : undefined;
    await ctx.reply(
      "📱 <b>Services</b>\n\nAbhi koi service active nahi hai. Admin panel se services add karein.",
      { parse_mode: "HTML", reply_markup: kb }
    );
    return;
  }
  await ctx.reply(
    `📱 <b>1. Select Service</b> (${services.length} available)\n` +
      `Kisi bhi service par click karein, phir country select karein:`,
    { parse_mode: "HTML", reply_markup: buildServicesKeyboard(services, 0) }
  );
}

async function sendWelcome(ctx) {
  const from = ctx.from;
  const fullName = [from.first_name, from.last_name].filter(Boolean).join(" ") || "User";
  db.upsertUser(from.id, from.username || "", fullName);
  const u = db.getUser(from.id);

  await ctx.reply(
    `👑 <b>Welcome to OTP KING, ${escapeHtml(fullName)}!</b>\n` +
      `💰 Balance: <b>${db.formatPrice(u ? u.balance : 0)}</b>\n\n` +
      `Neeche menu se <b>Services</b>, <b>TopUp</b>, ya <b>Settings</b> select karein.`,
    { parse_mode: "HTML", reply_markup: mainMenuKeyboard() }
  );
  await sendServicesScreen(ctx);
}

async function startBot() {
  const token = (process.env.BOT_TOKEN || "").trim();
  if (!token) {
    console.warn("[Bot] BOT_TOKEN missing — Telegram bot not started.");
    return null;
  }

  const bot = new Bot(token);
  botInstance = bot;

  bot.command("start", async (ctx) => {
    userSearchState.delete(String(ctx.from.id));
    if (!(await requireAccess(ctx))) return;
    await sendWelcome(ctx);
  });

  bot.callbackQuery("verify_join", async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    await ctx.answerCallbackQuery({ text: "✅ Verified! Welcome to OTP KING!" });
    try {
      await ctx.deleteMessage();
    } catch {}
    await sendWelcome(ctx);
  });

  bot.callbackQuery("noop", async (ctx) => {
    await ctx.answerCallbackQuery();
  });

  bot.hears("📱 Services", async (ctx) => {
    userSearchState.delete(String(ctx.from.id));
    if (!(await requireAccess(ctx))) return;
    await sendServicesScreen(ctx);
  });

  bot.hears("💳 TopUp", async (ctx) => {
    userSearchState.delete(String(ctx.from.id));
    if (!(await requireAccess(ctx))) return;
    const from = ctx.from;
    const fullName = [from.first_name, from.last_name].filter(Boolean).join(" ") || "User";
    db.upsertUser(from.id, from.username || "", fullName);
    const u = db.getUser(from.id);
    const support = db.getSetting("support_username", "@otpkingofficial").replace(/^@/, "");
    const topupText = db.getSetting("topup_text", "");

    const kb = new InlineKeyboard().url("📩 Contact Admin to TopUp", `https://t.me/${support}`);
    await ctx.reply(
      `💳 <b>TopUp Wallet — OTP KING</b>\n\n` +
        `👤 Your User ID: <code>${from.id}</code>\n` +
        `💰 Current Balance: <b>${db.formatPrice(u ? u.balance : 0)}</b>\n\n` +
        `${escapeHtml(topupText)}`,
      { parse_mode: "HTML", reply_markup: kb }
    );
  });

  bot.hears("⚙️ Settings", async (ctx) => {
    userSearchState.delete(String(ctx.from.id));
    if (!(await requireAccess(ctx))) return;
    const from = ctx.from;
    const fullName = [from.first_name, from.last_name].filter(Boolean).join(" ") || "User";
    db.upsertUser(from.id, from.username || "", fullName);
    const u = db.getUser(from.id);
    const orders = db.listOrders({ userId: from.id, limit: 100 });
    const support = db.getSetting("support_username", "@otpkingofficial").replace(/^@/, "");
    const channelUrl = db.getSetting("channel_url", "https://t.me/otpkingofficial");

    const kb = new InlineKeyboard()
      .text("📜 My Recent Orders", "my_orders")
      .row()
      .url("📢 Official Channel", channelUrl)
      .row()
      .url("🆘 Support", `https://t.me/${support}`);

    await ctx.reply(
      `⚙️ <b>Settings & Profile — OTP KING</b>\n\n` +
        `👤 Name: <b>${escapeHtml(fullName)}</b>\n` +
        `🆔 User ID: <code>${from.id}</code>\n` +
        `💰 Balance: <b>${db.formatPrice(u ? u.balance : 0)}</b>\n` +
        `📦 Total Orders: <b>${orders.length}</b>`,
      { parse_mode: "HTML", reply_markup: kb }
    );
  });

  bot.callbackQuery(/^svcs:(\d+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const page = Number(ctx.match[1]);
    const services = db.listServices(true);
    try {
      await ctx.editMessageText(
        `📱 <b>1. Select Service</b> (${services.length} available)\n` +
          `Kisi bhi service par click karein, phir country select karein:`,
        { parse_mode: "HTML", reply_markup: buildServicesKeyboard(services, page) }
      );
    } catch {}
    await ctx.answerCallbackQuery();
  });

  bot.callbackQuery(/^svc:([^:]+):([^:]+):(\d+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const slug = ctx.match[1];
    const sortMode = ctx.match[2];
    const page = Number(ctx.match[3]);
    const svc = db.getServiceBySlug(slug);
    if (!svc || !svc.enabled) {
      await ctx.answerCallbackQuery({ text: "❌ Service unavailable.", show_alert: true });
      return;
    }
    await ctx.answerCallbackQuery({ text: "⏳ Loading countries..." });
    const offers = await provider.fetchServiceOffers(slug, svc.ratio);
    if (!offers.length) {
      try {
        await ctx.editMessageText(
          `❌ ${svc.emoji || "📱"} <b>${escapeHtml(svc.name)}</b> ke liye abhi koi stock available nahi hai.`,
          {
            parse_mode: "HTML",
            reply_markup: new InlineKeyboard().text("🔙 Back to Services", "svcs:0"),
          }
        );
      } catch {}
      return;
    }
    try {
      await ctx.editMessageText(
        `${svc.emoji || "📱"} <b>${escapeHtml(svc.name)}</b>\n` +
          `<b>2. Select Country</b> (${offers.length} available • ${sortMode === "pop" ? "Popular" : "Cheapest"})\n` +
          `Buy karne ke liye country par click karein:`,
        {
          parse_mode: "HTML",
          reply_markup: buildCountriesKeyboard(slug, offers, sortMode, page),
        }
      );
    } catch {}
  });

  bot.callbackQuery(/^findc:([^:]+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const slug = ctx.match[1];
    userSearchState.set(String(ctx.from.id), { type: "country", serviceSlug: slug });
    await ctx.answerCallbackQuery();
    await ctx.reply("🔍 Country ka naam likh kar bhejein (e.g. <code>usa</code>, <code>england</code>, <code>pakistan</code>):", {
      parse_mode: "HTML",
    });
  });

  bot.callbackQuery(/^buy:([^:]+):([^:]+):([^:]+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const [, slug, country, operator] = ctx.match;
    const svc = db.getServiceBySlug(slug);
    if (!svc || !svc.enabled) {
      await ctx.answerCallbackQuery({ text: "❌ Service disabled.", show_alert: true });
      return;
    }

    const offers = await provider.fetchServiceOffers(slug, svc.ratio);
    const offer = offers.find((o) => o.country === country && o.operator === operator);
    if (!offer) {
      await ctx.answerCallbackQuery({ text: "❌ Stock khatam ho gaya hai.", show_alert: true });
      return;
    }

    const user = db.getUser(ctx.from.id);
    const bal = user ? Number(user.balance) : 0;
    if (bal < offer.price) {
      await ctx.answerCallbackQuery({
        text: `❌ Balance kam hai! Required: ${db.formatPrice(offer.price)}, Balance: ${db.formatPrice(bal)}`,
        show_alert: true,
      });
      return;
    }

    await ctx.answerCallbackQuery({ text: "⏳ Purchasing number..." });
    const res = await provider.buyActivation(country, operator, slug);
    if (!res.ok) {
      await ctx.reply(`❌ Purchase failed:\n<code>${escapeHtml(res.error)}</code>`, { parse_mode: "HTML" });
      return;
    }

    const orderId = String(res.data.id);
    const phone = String(res.data.phone);
    const newBal = db.adjustUserBalance(ctx.from.id, -offer.price, `Buy ${svc.name} (${country})`);
    db.createOrder({
      order_id: orderId,
      user_id: ctx.from.id,
      service_slug: slug,
      service_name: svc.name,
      country,
      operator,
      phone,
      provider_cost: offer.raw_cost,
      sell_price: offer.price,
    });

    const cInfo = getCountryInfo(country);
    await ctx.reply(
      `✅ <b>Number Purchased!</b>\n\n` +
        `🆔 Order ID: <code>${orderId}</code>\n` +
        `${svc.emoji || "📱"} Service: <b>${escapeHtml(svc.name)}</b>\n` +
        `${cInfo.flag} Country: <b>${escapeHtml(cInfo.name)}</b>\n` +
        `📱 Phone: <code>${escapeHtml(phone)}</code>\n` +
        `💸 Cost: <b>${db.formatPrice(offer.price)}</b>\n` +
        `💰 Remaining Balance: <b>${db.formatPrice(newBal)}</b>\n\n` +
        `⏳ OTP aate hi yahan auto-send ho jayega...`,
      { parse_mode: "HTML", reply_markup: orderActionKeyboard(orderId) }
    );

    startOtpPolling(ctx.chat.id, orderId);
  });

  bot.callbackQuery(/^chk:(.+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const orderId = ctx.match[1];
    const rec = db.getOrder(orderId);
    if (!rec) return ctx.answerCallbackQuery({ text: "Order not found.", show_alert: true });
    if (rec.status === "RECEIVED") {
      return ctx.answerCallbackQuery({ text: `🔑 OTP: ${rec.sms_code}`, show_alert: true });
    }
    const data = await provider.checkOrder(orderId);
    const smsList = data && Array.isArray(data.sms) ? data.sms : [];
    if (smsList.length > 0) {
      const latest = smsList[smsList.length - 1];
      const code = String(latest.code || latest.text || "N/A");
      db.updateOrderReceived(orderId, code, String(latest.text || code));
      await provider.finishOrder(orderId);
      await ctx.answerCallbackQuery({ text: `🔑 OTP: ${code}`, show_alert: true });
      await ctx.reply(
        `🎉 <b>OTP Received!</b>\n📱 <code>${escapeHtml(rec.phone)}</code>\n🔑 Code: <code>${escapeHtml(code)}</code>`,
        { parse_mode: "HTML" }
      );
    } else {
      await ctx.answerCallbackQuery({ text: "⏳ Abhi OTP nahi aaya. Wait karein..." });
    }
  });

  bot.callbackQuery(/^can:(.+)$/, async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const orderId = ctx.match[1];
    const rec = db.getOrder(orderId);
    if (!rec || rec.status !== "PENDING") {
      return ctx.answerCallbackQuery({ text: "Order already closed.", show_alert: true });
    }
    await provider.cancelOrder(orderId);
    const { refunded, amount } = db.refundOrderOnce(orderId, "CANCELED");
    if (refunded) {
      await ctx.answerCallbackQuery({ text: `✅ Canceled & ${db.formatPrice(amount)} refunded!`, show_alert: true });
      try {
        await ctx.editMessageText(
          `❌ <b>Order #${orderId} Canceled</b>\n💰 <b>${db.formatPrice(amount)}</b> refunded to your wallet.`,
          { parse_mode: "HTML" }
        );
      } catch {}
    } else {
      await ctx.answerCallbackQuery({ text: "Cancel failed.", show_alert: true });
    }
  });

  bot.callbackQuery("my_orders", async (ctx) => {
    if (!(await requireAccess(ctx))) return;
    const orders = db.listOrders({ userId: ctx.from.id, limit: 10 });
    if (!orders.length) {
      return ctx.answerCallbackQuery({ text: "Abhi koi order nahi hai.", show_alert: true });
    }
    const lines = ["📜 <b>Your Last 10 Orders:</b>\n"];
    for (const o of orders) {
      const c = getCountryInfo(o.country);
      const otp = o.sms_code ? ` | OTP: <code>${escapeHtml(o.sms_code)}</code>` : "";
      lines.push(
        `• <b>#${o.order_id}</b> ${escapeHtml(o.service_name)} (${c.flag} ${c.name}) — <code>${escapeHtml(o.phone)}</code> [${o.status}]${otp}`
      );
    }
    await ctx.answerCallbackQuery();
    await ctx.reply(lines.join("\n"), { parse_mode: "HTML" });
  });

  // Handle country search text input
  bot.on("message:text", async (ctx) => {
    const state = userSearchState.get(String(ctx.from.id));
    if (!state || state.type !== "country") return;
    userSearchState.delete(String(ctx.from.id));
    if (!(await requireAccess(ctx))) return;

    const svc = db.getServiceBySlug(state.serviceSlug);
    if (!svc) return;
    const q = ctx.message.text.trim().toLowerCase();
    const offers = await provider.fetchServiceOffers(svc.slug, svc.ratio);
    const matches = offers.filter(
      (o) => o.country.toLowerCase().includes(q) || o.country_name.toLowerCase().includes(q)
    );
    if (!matches.length) {
      await ctx.reply(`❌ "${escapeHtml(q)}" nahi mili. Available countries:`, {
        parse_mode: "HTML",
        reply_markup: buildCountriesKeyboard(svc.slug, offers, "pop", 0),
      });
      return;
    }
    await ctx.reply(`🔍 Results for "${escapeHtml(q)}" (${matches.length}):`, {
      parse_mode: "HTML",
      reply_markup: buildCountriesKeyboard(svc.slug, matches, "pop", 0),
    });
  });

  bot.catch((err) => {
    console.error("[Bot Error]", err.message);
  });

  const webappUrl = db.getSetting("webapp_url", "").trim();
  if (webappUrl) {
    bot.api
      .setChatMenuButton({
        menu_button: {
          type: "web_app",
          text: "👑 OTP KING",
          web_app: { url: `${webappUrl}/app` },
        },
      })
      .catch(() => {});
  }

  bot.start({
    onStart: (me) => console.log(`[Bot] @${me.username} is polling!`),
  }).catch((err) => {
    console.error("[Bot] Polling error (will retry if network recovers):", err.message);
  });

  return bot;
}

function getBot() {
  return botInstance;
}

module.exports = {
  startBot,
  getBot,
  isUserJoined,
  startOtpPolling,
  orderActionKeyboard,
  escapeHtml,
};
