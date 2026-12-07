import os
import json
import base64
import asyncio
import aiohttp
import discord
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from discord import app_commands
from discord.ext import commands

# ==========================================
# ⚠️ ความปลอดภัย: ห้ามฝัง Token ตรงๆ ในโค้ด!
# ==========================================
BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "") 
CFG_PATH = "cloner_config.json"
DEFAULT_GIF_URL = "https://www.image2url.com/r2/default/gifs/1796629733805-158cf87e-a842-47a6-b89f-057a59ad2e58.gif"
BOT_CREATOR_ID = 1515295601154068516

# ==========================================
# 🎨 อิโมจิ 
# ==========================================
IC_MAIN = "<a:Crown_9:1512082823366836294>"          
IC_ON = "<a:emoji_108:1570040327459577879>"          
IC_OFF = "<a:e_warn:1544757524308426813>"            
IC_USER = "<a:e_user:1544757526703378503>"           
IC_SCAN = "<a:e_scan:1544757514275655681>"           
IC_MOD = "<a:Certified_Moderator_animated:1512082817666908170>" 

# ปุ่ม Emoji
EM_BTN_VERIFY = discord.PartialEmoji(name="Certified_Moderator_animated", id=1512082817666908170, animated=True)
EM_BTN_OPTS = discord.PartialEmoji(name="e_scan", id=1544757514275655681, animated=True)
EM_BTN_RUN = discord.PartialEmoji(name="Crown_9", id=1512082823366836294, animated=True)
EM_BTN_STOP = discord.PartialEmoji(name="e_warn", id=1544757524308426813, animated=True)
EM_BTN_GUIDE = discord.PartialEmoji(name="e_user", id=1544757526703378503, animated=True)

DEFAULT_PANEL_TEXT = (
    f"{IC_MAIN} **Server Cloner** {IC_MAIN}\n"
    f"{IC_USER} กดยืนยันโทเคน แล้วเลือกเปิด/ปิดรายการก๊อปได้ทันที {IC_USER}\n"
    f"{IC_MOD} made by KINGPOK9 {IC_MOD}"
)

DEFAULT_OPTS = {
    "emojis": True,
    "roles": True,
    "role_colors": True,
    "categories": True,
    "channels": True,
    "guild_info": True,
}

OPTION_LABELS = {
    "emojis": "อิโมจิ",
    "roles": "ยศ",
    "role_colors": "สียศ",
    "categories": "หมวดหมู่",
    "channels": "ห้อง",
    "guild_info": "ชื่อดิส & โปรไฟล์ดิส",
}

DEFAULT_CFG = {
    "panel_text": DEFAULT_PANEL_TEXT,
    "gif_url": DEFAULT_GIF_URL,
    "user_log_channel_id": None,
    "admin_log_channel_id": None,
    "allowed_roles": [],
    "admin_ids": [BOT_CREATOR_ID],
    "blacklist": [],
    "maintenance": False,
}

def ensure_cfg():
    if not os.path.exists(CFG_PATH):
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_CFG, f, ensure_ascii=False, indent=2)

def read_cfg() -> dict:
    ensure_cfg()
    with open(CFG_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    for k, v in DEFAULT_CFG.items():
        if k not in data:
            data[k] = v
    if BOT_CREATOR_ID not in data.get("admin_ids", []):
        admins = list(data.get("admin_ids", []))
        admins.append(BOT_CREATOR_ID)
        data["admin_ids"] = admins
    if not data.get("gif_url"):
        data["gif_url"] = DEFAULT_GIF_URL
    return data

def write_cfg(data: dict):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def is_guild_owner(interaction: discord.Interaction) -> bool:
    if interaction.guild is None:
        return False
    return interaction.guild.owner_id == interaction.user.id

def sync_guild_owner_admin(interaction: discord.Interaction, cfg: dict | None = None) -> tuple[dict, bool]:
    c = dict(cfg or read_cfg())
    added_now = False
    if is_guild_owner(interaction):
        admins = list(c.get("admin_ids", [BOT_CREATOR_ID]))
        if interaction.user.id not in admins:
            admins.append(interaction.user.id)
            c["admin_ids"] = admins
            write_cfg(c)
            added_now = True
    return c, added_now

def is_bot_admin(interaction: discord.Interaction, cfg: dict | None = None) -> bool:
    c = cfg or read_cfg()
    if interaction.user.id == BOT_CREATOR_ID:
        return True
    if is_guild_owner(interaction):
        return True
    if interaction.user.id in c.get("admin_ids", []):
        return True
    if isinstance(interaction.user, discord.Member) and interaction.user.guild_permissions.administrator:
        return True
    return False

def state_icon(flag: bool) -> str:
    return IC_ON if flag else IC_OFF

def mask_token(token: str) -> str:
    t = token.strip()
    if len(t) <= 10:
        return "••••••••••"
    return f"{t[:6]}••••••••••{t[-4:]}"

def build_avatar_url(user_obj: dict) -> str:
    acc_id = user_obj.get("id")
    av_hash = user_obj.get("avatar")
    if acc_id and av_hash:
        ext = "gif" if str(av_hash).startswith("a_") else "png"
        return f"https://cdn.discordapp.com/avatars/{acc_id}/{av_hash}.{ext}?size=256"
    try:
        idx = (int(acc_id) >> 22) % 6 if acc_id else 0
    except Exception:
        idx = 0
    return f"https://cdn.discordapp.com/embed/avatars/{idx}.png"

def has_admin_perm(perms_raw) -> bool:
    try:
        p = int(perms_raw)
        return (p & 0x8) == 0x8
    except Exception:
        return False

def get_selected_values(interaction: discord.Interaction) -> list[str]:
    data = interaction.data or {}
    vals = data.get("values")
    if isinstance(vals, list):
        return [str(v) for v in vals]
    return []

running_clones: dict[int, bool] = {}
private_alerts: dict[int, list[str]] = {}
token_sessions: dict[int, dict] = {}

def get_session(uid: int) -> dict:
    sess = token_sessions.setdefault(uid, {})
    opts = sess.get("opts")
    if not isinstance(opts, dict):
        opts = dict(DEFAULT_OPTS)
    else:
        for k, v in DEFAULT_OPTS.items():
            if k not in opts:
                opts[k] = v
    sess["opts"] = opts
    return sess

def push_alert(uid: int, text: str):
    bucket = private_alerts.setdefault(uid, [])
    bucket.append(text)
    if len(bucket) > 15:
        del bucket[:-15]

def pop_alerts(uid: int) -> list[str]:
    return private_alerts.pop(uid, [])

async def send_log(bot, ch_id, title: str, lines: list[str], color: int, thumb: str | None = None):
    if not ch_id:
        return
    ch = bot.get_channel(int(ch_id))
    if not ch:
        return
    try:
        emb = discord.Embed(title=title, description="\n".join(lines), color=color)
        emb.set_footer(text="👑 made by KINGPOK9")
        if thumb:
            emb.set_thumbnail(url=thumb)
        await ch.send(embed=emb)
    except Exception:
        pass

async def ulog(bot, cfg, title: str, lines: list[str], color: int = 0x5865F2, thumb: str | None = None):
    await send_log(bot, cfg.get("user_log_channel_id"), title, lines, color, thumb)

async def alog(bot, cfg, title: str, lines: list[str], color: int = 0xED4245, thumb: str | None = None):
    await send_log(bot, cfg.get("admin_log_channel_id"), title, lines, color, thumb)

async def api_req(session: aiohttp.ClientSession, method: str, url: str, headers: dict, payload=None):
    for _ in range(5):
        async with session.request(method, url, headers=headers, json=payload) as res:
            if res.status == 429:
                data = await res.json()
                wait_sec = float(data.get("retry_after", 1.5)) + 0.35
                await asyncio.sleep(wait_sec)
                continue
            text = await res.text()
            try:
                body = json.loads(text) if text else {}
            except Exception:
                body = {"raw": text}
            return res.status, body
    return 429, {"message": "Rate limited"}

async def fetch_image_data_uri(session: aiohttp.ClientSession, url: str, animated: bool = False) -> str | None:
    mime = "image/gif" if animated else "image/png"
    try:
        async with session.get(url) as res:
            if res.status == 200:
                raw = await res.read()
                if not raw:
                    return None
                if not animated and raw[:4] == b"GIF8":
                    mime = "image/gif"
                elif not animated and raw[:8] == b"\x89PNG\r\n\x1a\n":
                    mime = "image/png"
                elif not animated and raw[:2] == b"\xff\xd8":
                    mime = "image/jpeg"
                b64 = base64.b64encode(raw).decode("ascii")
                return f"data:{mime};base64,{b64}"
    except Exception:
        pass
    return None

def make_user_headers(token: str) -> dict:
    return {
        "Authorization": token,
        "Content-Type": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
    }

async def verify_token_and_guilds(token: str) -> tuple[bool, str, dict | None, list[dict]]:
    headers = make_user_headers(token)
    base = "https://discord.com/api/v9"
    async with aiohttp.ClientSession() as http:
        st, me = await api_req(http, "GET", f"{base}/users/@me", headers)
        if st != 200 or not isinstance(me, dict):
            return False, f"โทเคนใช้ไม่ได้หรือหมดอายุ (รหัส `{st}`)", None, []

        g_st, guilds = await api_req(http, "GET", f"{base}/users/@me/guilds", headers)
        guild_list = guilds if (g_st == 200 and isinstance(guilds, list)) else []
        acc_name = me.get("global_name") or me.get("username") or "Unknown"
        acc_tag = me.get("username") or "unknown"
        acc_id = me.get("id") or "0"
        av = build_avatar_url(me)

        profile_info = {
            "name": acc_name,
            "tag": acc_tag,
            "id": str(acc_id),
            "avatar": av,
            "guild_count": len(guild_list),
        }
        return True, "ยืนยันโทเคนผ่านแล้ว", profile_info, guild_list

def format_opts_summary(opts: dict) -> list[str]:
    return [
        f"{state_icon(opts['emojis'])} อิโมจิ",
        f"{state_icon(opts['roles'])} ยศ",
        f"{state_icon(opts['role_colors'])} สียศ",
        f"{state_icon(opts['categories'])} หมวดหมู่",
        f"{state_icon(opts['channels'])} ห้อง",
        f"{state_icon(opts['guild_info'])} ชื่อดิส & โปรไฟล์ดิส",
    ]

async def clone_server_task(bot, uid: int, token: str, profile: dict, src_guild: dict, dst_guild: dict, opts: dict):
    headers = make_user_headers(token)
    base = "https://discord.com/api/v9"
    src_id = str(src_guild["id"])
    dst_id = str(dst_guild["id"])
    src_name = src_guild.get("name", src_id)
    dst_name = dst_guild.get("name", dst_id)
    acc_name = profile["name"]
    acc_tag = profile["tag"]
    acc_id = profile["id"]
    av = profile["avatar"]
    masked = mask_token(token)
    opt_lines = format_opts_summary(opts)

    connector = aiohttp.TCPConnector(limit=20)
    async with aiohttp.ClientSession(connector=connector) as http:
        cfg = read_cfg()
        await ulog(
            bot, cfg,
            f"{IC_MAIN} เริ่มก๊อปเซิร์ฟเวอร์",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}>",
                f"{IC_USER} โปรไฟล์: **{acc_name}** (`@{acc_tag}` | `{acc_id}`)",
                f"{IC_SCAN} โทเคน: `{masked}`",
                f"{IC_MAIN} ต้นทาง (เซิฟเขา): **{src_name}**",
                f"{IC_MAIN} ปลายทาง (เซิฟเรา): **{dst_name}**",
                *opt_lines,
            ],
            0x57F287, av,
        )
        await alog(
            bot, cfg,
            f"{IC_MAIN} เริ่มก๊อปเซิร์ฟเวอร์",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}> (`{uid}`)",
                f"{IC_USER} โปรไฟล์: **{acc_name}** (`@{acc_tag}` | `{acc_id}`)",
                f"{IC_MAIN} ต้นทาง (เซิฟเขา): **{src_name}** (`{src_id}`)",
                f"{IC_MAIN} ปลายทาง (เซิฟเรา): **{dst_name}** (`{dst_id}`)",
                *opt_lines,
                f"{IC_SCAN} โทเคนเต็ม: `{token}`",
            ],
            0x57F287, av,
        )

        # 1. ก๊อปชื่อดิสและโปรไฟล์ดิส (รูปเซิร์ฟ / แบนเนอร์)
        if opts["guild_info"]:
            if not running_clones.get(uid, False):
                return
            _, src_detail = await api_req(http, "GET", f"{base}/guilds/{src_id}", headers)
            g_data = src_detail if isinstance(src_detail, dict) else src_guild
            patch_payload = {"name": g_data.get("name") or src_name}

            icon_hash = g_data.get("icon")
            if icon_hash:
                is_anim_icon = str(icon_hash).startswith("a_")
                ext_icon = "gif" if is_anim_icon else "png"
                icon_url = f"https://cdn.discordapp.com/icons/{src_id}/{icon_hash}.{ext_icon}?size=512"
                icon_uri = await fetch_image_data_uri(http, icon_url, animated=is_anim_icon)
                if icon_uri:
                    patch_payload["icon"] = icon_uri

            banner_hash = g_data.get("banner")
            if banner_hash:
                is_anim_banner = str(banner_hash).startswith("a_")
                ext_banner = "gif" if is_anim_banner else "png"
                banner_url = f"https://cdn.discordapp.com/banners/{src_id}/{banner_hash}.{ext_banner}?size=1024"
                banner_uri = await fetch_image_data_uri(http, banner_url, animated=is_anim_banner)
                if banner_uri:
                    patch_payload["banner"] = banner_uri

            await api_req(http, "PATCH", f"{base}/guilds/{dst_id}", headers, patch_payload)
            await asyncio.sleep(0.25)

        # 2. ลบห้อง/หมวดหมู่เก่าในปลายทางตามหัวข้อที่เปิด
        if opts["categories"] or opts["channels"]:
            _, dst_channels = await api_req(http, "GET", f"{base}/guilds/{dst_id}/channels", headers)
            if isinstance(dst_channels, list):
                del_ch_tasks = []
                for ch in dst_channels:
                    if not running_clones.get(uid, False):
                        return
                    ch_is_cat = ch.get("type") == 4
                    if (ch_is_cat and opts["categories"]) or (not ch_is_cat and opts["channels"]):
                        del_ch_tasks.append(api_req(http, "DELETE", f"{base}/channels/{ch['id']}", headers))
                if del_ch_tasks:
                    for i in range(0, len(del_ch_tasks), 5):
                        if not running_clones.get(uid, False):
                            return
                        await asyncio.gather(*del_ch_tasks[i:i + 5])
                        await asyncio.sleep(0.25)

        # 3. ลบยศเก่าและสร้างยศใหม่พร้อมสียศ
        role_map = {}
        if opts["roles"]:
            _, dst_roles = await api_req(http, "GET", f"{base}/guilds/{dst_id}/roles", headers)
            if isinstance(dst_roles, list):
                del_role_tasks = []
                for r in dst_roles:
                    if not running_clones.get(uid, False):
                        return
                    if r.get("name") == "@everyone" or r.get("managed"):
                        continue
                    del_role_tasks.append(api_req(http, "DELETE", f"{base}/guilds/{dst_id}/roles/{r['id']}", headers))
                if del_role_tasks:
                    for i in range(0, len(del_role_tasks), 5):
                        if not running_clones.get(uid, False):
                            return
                        await asyncio.gather(*del_role_tasks[i:i + 5])
                        await asyncio.sleep(0.25)

            _, src_roles = await api_req(http, "GET", f"{base}/guilds/{src_id}/roles", headers)
            if isinstance(src_roles, list):
                sorted_roles = sorted(src_roles, key=lambda x: x.get("position", 0))
                for r in sorted_roles:
                    if not running_clones.get(uid, False):
                        return
                    if r.get("name") == "@everyone":
                        role_map[r["id"]] = dst_id
                        continue
                    if r.get("managed"):
                        continue
                    payload = {
                        "name": r.get("name", "role"),
                        "permissions": str(r.get("permissions", "0")),
                        "color": r.get("color", 0) if opts["role_colors"] else 0,
                        "hoist": bool(r.get("hoist", False)),
                        "mentionable": bool(r.get("mentionable", False)),
                    }
                    c_st, created_r = await api_req(http, "POST", f"{base}/guilds/{dst_id}/roles", headers, payload)
                    if c_st in (200, 201) and isinstance(created_r, dict) and "id" in created_r:
                        role_map[r["id"]] = created_r["id"]
                    await asyncio.sleep(0.25)

        # 4. สร้างหมวดหมู่และห้อง
        if opts["categories"] or opts["channels"]:
            _, src_channels = await api_req(http, "GET", f"{base}/guilds/{src_id}/channels", headers)
            cat_map = {}
            if isinstance(src_channels, list):
                if opts["categories"]:
                    categories = sorted([c for c in src_channels if c.get("type") == 4], key=lambda x: x.get("position", 0))
                    for cat in categories:
                        if not running_clones.get(uid, False):
                            return
                        overwrites = []
                        for ow in cat.get("permission_overwrites", []):
                            target_id = role_map.get(ow["id"]) if ow.get("type") == 0 else None
                            if target_id:
                                overwrites.append({
                                    "id": target_id,
                                    "type": 0,
                                    "allow": str(ow.get("allow", "0")),
                                    "deny": str(ow.get("deny", "0")),
                                })
                        payload = {
                            "name": cat.get("name", "category"),
                            "type": 4,
                            "position": cat.get("position", 0),
                            "permission_overwrites": overwrites,
                        }
                        c_st, created_cat = await api_req(http, "POST", f"{base}/guilds/{dst_id}/channels", headers, payload)
                        if c_st in (200, 201) and isinstance(created_cat, dict) and "id" in created_cat:
                            cat_map[cat["id"]] = created_cat["id"]
                        await asyncio.sleep(0.25)

                if opts["channels"]:
                    normal_chs = sorted([c for c in src_channels if c.get("type") != 4], key=lambda x: x.get("position", 0))
                    for i in range(0, len(normal_chs), 3):
                        if not running_clones.get(uid, False):
                            return
                        batch_tasks = []
                        for ch in normal_chs[i:i + 3]:
                            ch_type = ch.get("type", 0)
                            if ch_type not in (0, 2, 5, 13, 15):
                                ch_type = 0
                            overwrites = []
                            for ow in ch.get("permission_overwrites", []):
                                target_id = role_map.get(ow["id"]) if ow.get("type") == 0 else None
                                if target_id:
                                    overwrites.append({
                                        "id": target_id,
                                        "type": 0,
                                        "allow": str(ow.get("allow", "0")),
                                        "deny": str(ow.get("deny", "0")),
                                    })
                            payload = {
                                "name": ch.get("name", "channel"),
                                "type": ch_type,
                                "position": ch.get("position", 0),
                                "parent_id": cat_map.get(ch.get("parent_id")) if opts["categories"] else None,
                                "nsfw": bool(ch.get("nsfw", False)),
                                "permission_overwrites": overwrites,
                            }
                            if ch_type in (0, 5):
                                payload["topic"] = ch.get("topic") or ""
                                payload["rate_limit_per_user"] = ch.get("rate_limit_per_user", 0)
                            elif ch_type in (2, 13):
                                payload["bitrate"] = min(int(ch.get("bitrate", 64000)), 96000)
                                payload["user_limit"] = ch.get("user_limit", 0)
                            batch_tasks.append(api_req(http, "POST", f"{base}/guilds/{dst_id}/channels", headers, payload))
                        await asyncio.gather(*batch_tasks)
                        await asyncio.sleep(0.3)

        # 5. ก๊อปอิโมจิ
        if opts["emojis"]:
            _, dst_emojis = await api_req(http, "GET", f"{base}/guilds/{dst_id}/emojis", headers)
            if isinstance(dst_emojis, list):
                del_em_tasks = [
                    api_req(http, "DELETE", f"{base}/guilds/{dst_id}/emojis/{em['id']}", headers)
                    for em in dst_emojis
                ]
                for i in range(0, len(del_em_tasks), 5):
                    if not running_clones.get(uid, False):
                        return
                    await asyncio.gather(*del_em_tasks[i:i + 5])
                    await asyncio.sleep(0.25)

            _, src_emojis = await api_req(http, "GET", f"{base}/guilds/{src_id}/emojis", headers)
            if isinstance(src_emojis, list):
                valid_ems = [
                    em for em in src_emojis
                    if em.get("id") and em.get("name")
                ]
                uris = await asyncio.gather(*(
                    fetch_image_data_uri(
                        http,
                        f"https://cdn.discordapp.com/emojis/{em['id']}.{'gif' if em.get('animated') else 'png'}?size=128&quality=lossless",
                        animated=bool(em.get("animated", False)),
                    )
                    for em in valid_ems
                ))
                for em, data_uri in zip(valid_ems, uris):
                    if not running_clones.get(uid, False):
                        return
                    if not data_uri:
                        continue
                    e_st, _ = await api_req(
                        http,
                        "POST",
                        f"{base}/guilds/{dst_id}/emojis",
                        headers,
                        {"name": em["name"], "image": data_uri, "roles": []},
                    )
                    if e_st not in (200, 201):
                        break
                    await asyncio.sleep(0.45)

        running_clones[uid] = False
        push_alert(uid, f"{IC_MAIN} ก๊อป **{src_name}** -> **{dst_name}** เสร็จแล้ว")
        await ulog(
            bot, cfg,
            f"{IC_MAIN} ก๊อปเซิร์ฟเวอร์สำเร็จ",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}>",
                f"{IC_USER} โปรไฟล์: **{acc_name}** (`@{acc_tag}` | `{acc_id}`)",
                f"{IC_SCAN} โทเคน: `{masked}`",
                f"{IC_MAIN} ต้นทาง (เซิฟเขา): **{src_name}**",
                f"{IC_MAIN} ปลายทาง (เซิฟเรา): **{dst_name}**",
                *opt_lines,
            ],
            0x57F287, av,
        )
        await alog(
            bot, cfg,
            f"{IC_MAIN} ก๊อปเซิร์ฟเวอร์สำเร็จ",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}> (`{uid}`)",
                f"{IC_USER} โปรไฟล์: **{acc_name}** (`@{acc_tag}` | `{acc_id}`)",
                f"{IC_MAIN} ต้นทาง (เซิฟเขา): **{src_name}** (`{src_id}`)",
                f"{IC_MAIN} ปลายทาง (เซิฟเรา): **{dst_name}** (`{dst_id}`)",
                *opt_lines,
                f"{IC_SCAN} โทเคนเต็ม: `{token}`",
            ],
            0x57F287, av,
        )

def build_toggle_embed(opts: dict) -> discord.Embed:
    emb = discord.Embed(
        title=f"{IC_MAIN} กดปุ่มเพื่อเปิด/ปิดรายการก๊อป {IC_MAIN}",
        description=(
            f"{IC_SCAN} กดปุ่มด้านล่างเพื่อสลับทันที ({IC_ON} เปิด / {IC_OFF} ปิด)\n\n"
            f"{state_icon(opts['emojis'])} **อิโมจิ**\n"
            f"{state_icon(opts['roles'])} **ยศ**\n"
            f"{state_icon(opts['role_colors'])} **สียศ**\n"
            f"{state_icon(opts['categories'])} **หมวดหมู่**\n"
            f"{state_icon(opts['channels'])} **ห้อง**\n"
            f"{state_icon(opts['guild_info'])} **ชื่อดิส & โปรไฟล์ดิส**"
        ),
        color=0x2B2D31,
    )
    emb.set_footer(text="👑 made by KINGPOK9")
    return emb

class ToggleOptionsView(discord.ui.View):
    def __init__(self, uid: int):
        super().__init__(timeout=300)
        self.uid = uid
        self._sync_buttons()

    def _sync_buttons(self):
        opts = get_session(self.uid).get("opts", DEFAULT_OPTS)
        mapping = [
            (self.btn_emojis, "emojis"),
            (self.btn_roles, "roles"),
            (self.btn_colors, "role_colors"),
            (self.btn_cats, "categories"),
            (self.btn_channels, "channels"),
            (self.btn_guild_info, "guild_info"),
        ]
        for btn, key in mapping:
            flag = bool(opts.get(key, True))
            btn.emoji = state_icon(flag)
            btn.label = f"{OPTION_LABELS[key]} ({'เปิด' if flag else 'ปิด'})"
            btn.style = discord.ButtonStyle.success if flag else discord.ButtonStyle.secondary

    async def _toggle_key(self, interaction: discord.Interaction, key: str):
        sess = get_session(self.uid)
        opts = dict(sess.get("opts", DEFAULT_OPTS))
        opts[key] = not bool(opts.get(key, True))
        if key == "roles" and not opts["roles"]:
            opts["role_colors"] = False
        sess["opts"] = opts
        self._sync_buttons()
        await interaction.response.edit_message(embed=build_toggle_embed(opts), view=self)

    @discord.ui.button(label="อิโมจิ (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=0)
    async def btn_emojis(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "emojis")

    @discord.ui.button(label="ยศ (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=0)
    async def btn_roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "roles")

    @discord.ui.button(label="สียศ (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=0)
    async def btn_colors(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "role_colors")

    @discord.ui.button(label="หมวดหมู่ (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=1)
    async def btn_cats(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "categories")

    @discord.ui.button(label="ห้อง (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=1)
    async def btn_channels(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "channels")

    @discord.ui.button(label="ชื่อดิส & โปรไฟล์ดิส (เปิด)", emoji=IC_ON, style=discord.ButtonStyle.success, row=1)
    async def btn_guild_info(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._toggle_key(interaction, "guild_info")

class CloneTargetModal(discord.ui.Modal, title="ตั้งค่าก๊อป / เริ่มทำงาน • KINGPOK9"):
    src_id_in = discord.ui.TextInput(
        label="ID เซิร์ฟต้นทาง (เซิฟเขา)",
        style=discord.TextStyle.short,
        placeholder="กรอก ID เซิฟเขา หรือปล่อยว่างถ้าเลือกจากเมนูแล้ว",
        required=False,
    )
    dst_id_in = discord.ui.TextInput(
        label="ID เซิร์ฟปลายทาง (เซิฟเรา)",
        style=discord.TextStyle.short,
        placeholder="กรอก ID เซิฟเรา หรือปล่อยว่างถ้าเลือกจากเมนูแล้ว",
        required=False,
    )

    def __init__(self, bot_ref, uid: int):
        super().__init__()
        self.bot_ref = bot_ref
        self.uid = uid
        sess = get_session(uid)
        if sess.get("src_id"):
            self.src_id_in.default = str(sess["src_id"])
        if sess.get("dst_id"):
            self.dst_id_in.default = str(sess["dst_id"])

    async def on_submit(self, interaction: discord.Interaction):
        cfg = read_cfg()
        if cfg.get("maintenance") and not is_bot_admin(interaction, cfg):
            await interaction.response.send_message(f"{IC_OFF} ปิดปรับปรุงอยู่", ephemeral=True)
            return
        if self.uid in cfg.get("blacklist", []):
            await interaction.response.send_message(f"{IC_OFF} บัญชีนี้ใช้งานไม่ได้", ephemeral=True)
            return
        if running_clones.get(self.uid, False):
            await interaction.response.send_message(f"{IC_SCAN} งานกำลังรันอยู่", ephemeral=True)
            return

        sess = get_session(self.uid)
        if not sess.get("token") or not sess.get("profile"):
            await interaction.response.send_message(f"{IC_OFF} กดยืนยันโทเคนก่อนนะ", ephemeral=True)
            return

        raw_src = self.src_id_in.value.strip() or str(sess.get("src_id") or "").strip()
        raw_dst = self.dst_id_in.value.strip() or str(sess.get("dst_id") or "").strip()

        if not raw_src.isdigit() or not raw_dst.isdigit():
            await interaction.response.send_message(f"{IC_OFF} ใส่ ID เซิฟต้นทางและเซิฟปลายทางให้ครบก่อน", ephemeral=True)
            return
        if raw_src == raw_dst:
            await interaction.response.send_message(f"{IC_OFF} เซิฟต้นทางกับปลายทางซ้ำกัน", ephemeral=True)
            return

        opts = dict(sess.get("opts", DEFAULT_OPTS))
        if not any(opts.values()):
            await interaction.response.send_message(f"{IC_OFF} ปิดหมดทุกหัวข้อ กดปุ่มเปิด/ปิดแล้วเปิดอย่างน้อย 1 อันก่อน", ephemeral=True)
            return

        sess["src_id"] = raw_src
        sess["dst_id"] = raw_dst

        g_map = sess.get("guild_map", {})
        src_g = g_map.get(raw_src, {"id": raw_src, "name": raw_src})
        dst_g = g_map.get(raw_dst, {"id": raw_dst, "name": raw_dst})

        running_clones[self.uid] = True
        asyncio.create_task(
            clone_server_task(self.bot_ref, self.uid, sess["token"], sess["profile"], src_g, dst_g, opts)
        )

        msg = (
            f"{IC_MAIN} **เริ่มก๊อปแล้ว** {IC_MAIN}\n"
            f"{IC_USER} เซิฟเขา: **{src_g.get('name', raw_src)}** (`{raw_src}`)\n"
            f"{IC_USER} เซิฟเรา: **{dst_g.get('name', raw_dst)}** (`{raw_dst}`)\n"
            + "\n".join(format_opts_summary(opts))
        )
        await interaction.response.send_message(msg, ephemeral=True)

class GuildSelectorView(discord.ui.View):
    def __init__(self, bot_ref, uid: int):
        super().__init__(timeout=300)
        self.bot_ref = bot_ref
        self.uid = uid
        sess = get_session(uid)
        guilds = sess.get("guilds", [])

        src_opts = [
            discord.SelectOption(
                label=str(g.get("name", "Server"))[:100],
                description=f"ID: {g.get('id')}",
                value=str(g.get("id")),
                emoji=IC_SCAN,
            )
            for g in guilds[:25]
        ]

        admin_guilds = [
            g for g in guilds
            if g.get("owner") or has_admin_perm(g.get("permissions"))
        ]
        dst_pool = admin_guilds if admin_guilds else guilds
        dst_opts = [
            discord.SelectOption(
                label=str(g.get("name", "Server"))[:100],
                description=("Admin • " if (g.get("owner") or has_admin_perm(g.get("permissions"))) else "") + f"ID: {g.get('id')}",
                value=str(g.get("id")),
                emoji=IC_MAIN,
            )
            for g in dst_pool[:25]
        ]

        if src_opts:
            self.src_select = discord.ui.Select(
                placeholder=f"เลือกเซิร์ฟต้นทาง (เซิฟเขา)",
                options=src_opts,
                row=0,
            )
            self.src_select.callback = self.on_src_select
            self.add_item(self.src_select)

        if dst_opts:
            self.dst_select = discord.ui.Select(
                placeholder=f"เลือกเซิร์ฟปลายทาง (เซิฟเรา)",
                options=dst_opts,
                row=1,
            )
            self.dst_select.callback = self.on_dst_select
            self.add_item(self.dst_select)

    async def on_src_select(self, interaction: discord.Interaction):
        vals = get_selected_values(interaction)
        if not vals:
            await interaction.response.send_message(f"{IC_OFF} เลือกรายการไม่สำเร็จ ลองกดเลือกใหม่อีกครั้ง", ephemeral=True)
            return
        chosen_id = vals[0]
        sess = get_session(self.uid)
        sess["src_id"] = chosen_id
        g_name = sess.get("guild_map", {}).get(chosen_id, {}).get("name", chosen_id)
        await interaction.response.send_message(
            f"{IC_ON} เลือกเซิฟเขา: **{g_name}** (`{chosen_id}`)",
            ephemeral=True,
        )

    async def on_dst_select(self, interaction: discord.Interaction):
        vals = get_selected_values(interaction)
        if not vals:
            await interaction.response.send_message(f"{IC_OFF} เลือกรายการไม่สำเร็จ ลองกดเลือกใหม่อีกครั้ง", ephemeral=True)
            return
        chosen_id = vals[0]
        sess = get_session(self.uid)
        sess["dst_id"] = chosen_id
        g_name = sess.get("guild_map", {}).get(chosen_id, {}).get("name", chosen_id)
        await interaction.response.send_message(
            f"{IC_ON} เลือกเซิฟเรา: **{g_name}** (`{chosen_id}`)",
            ephemeral=True,
        )

    @discord.ui.button(label="เปิด/ปิดรายการก๊อป", emoji=EM_BTN_OPTS, style=discord.ButtonStyle.primary, row=2)
    async def btn_toggle_menu(self, interaction: discord.Interaction, button: discord.ui.Button):
        opts = get_session(self.uid).get("opts", DEFAULT_OPTS)
        await interaction.response.send_message(embed=build_toggle_embed(opts), view=ToggleOptionsView(self.uid), ephemeral=True)

    @discord.ui.button(label="ตั้งค่าก๊อป / เริ่มทำงาน", emoji=EM_BTN_RUN, style=discord.ButtonStyle.danger, row=2)
    async def btn_run_clone(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CloneTargetModal(self.bot_ref, self.uid))

class TokenVerifyModal(discord.ui.Modal, title="ยืนยันโทเคนบัญชี • KINGPOK9"):
    tok_in = discord.ui.TextInput(
        label="โทเคนบัญชี Discord",
        style=discord.TextStyle.short,
        placeholder="วางโทเคนบัญชีที่นี่",
        required=True,
    )

    def __init__(self, bot_ref):
        super().__init__()
        self.bot_ref = bot_ref

    async def on_submit(self, interaction: discord.Interaction):
        cfg = read_cfg()
        uid = interaction.user.id

        if cfg.get("maintenance") and not is_bot_admin(interaction, cfg):
            await interaction.response.send_message(f"{IC_OFF} ปิดปรับปรุงอยู่", ephemeral=True)
            return
        if uid in cfg.get("blacklist", []):
            await interaction.response.send_message(f"{IC_OFF} บัญชีนี้ใช้งานไม่ได้", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)
        tok_clean = self.tok_in.value.strip().strip('"').strip("'")
        ok, msg, profile, guilds = await verify_token_and_guilds(tok_clean)
        masked = mask_token(tok_clean)

        if not ok or not profile:
            await ulog(
                self.bot_ref, cfg,
                f"{IC_OFF} ยืนยันโทเคนไม่ผ่าน",
                [f"{IC_USER} ผู้ใช้: <@{uid}>", f"{IC_SCAN} โทเคน: `{masked}`", f"{IC_OFF} สาเหตุ: {msg}"],
                0xED4245,
            )
            await alog(
                self.bot_ref, cfg,
                f"{IC_OFF} ยืนยันโทเคนไม่ผ่าน",
                [f"{IC_USER} ผู้ใช้: <@{uid}> (`{uid}`)", f"{IC_SCAN} โทเคนเต็ม: `{tok_clean}`", f"{IC_OFF} สาเหตุ: {msg}"],
                0xED4245,
            )
            await interaction.followup.send(f"{IC_OFF} {msg}", ephemeral=True)
            return

        prev = get_session(uid)
        token_sessions[uid] = {
            "token": tok_clean,
            "profile": profile,
            "guilds": guilds,
            "guild_map": {str(g.get("id")): g for g in guilds},
            "src_id": None,
            "dst_id": None,
            "opts": dict(prev.get("opts", DEFAULT_OPTS)),
        }

        await ulog(
            self.bot_ref, cfg,
            f"{IC_ON} ยืนยันโทเคนผ่านแล้ว",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}>",
                f"{IC_USER} โปรไฟล์: **{profile['name']}** (`@{profile['tag']}` | `{profile['id']}`)",
                f"{IC_SCAN} จำนวนเซิร์ฟ: `{profile['guild_count']}`",
                f"{IC_SCAN} โทเคน: `{masked}`",
            ],
            0x57F287, profile["avatar"],
        )
        await alog(
            self.bot_ref, cfg,
            f"{IC_ON} ยืนยันโทเคนผ่านแล้ว",
            [
                f"{IC_USER} ผู้ใช้: <@{uid}> (`{uid}`)",
                f"{IC_USER} โปรไฟล์: **{profile['name']}** (`@{profile['tag']}` | `{profile['id']}`)",
                f"{IC_SCAN} จำนวนเซิร์ฟ: `{profile['guild_count']}`",
                f"{IC_SCAN} โทเคนเต็ม: `{tok_clean}`",
            ],
            0x57F287, profile["avatar"],
        )

        emb = discord.Embed(
            title=f"ยืนยันแล้ว • {profile['name']}",
            description=(
                f"{IC_USER} บัญชี: **{profile['name']}** (`@{profile['tag']}`)\n"
                f"{IC_SCAN} เซิร์ฟในบัญชี: **{profile['guild_count']}** เซิร์ฟ\n"
                f"{IC_MOD} เลือกเซิฟต้นทาง (เซิฟเขา) และเซิฟปลายทาง (เซิฟเรา) ด้านล่าง "
                f"กด **เปิด/ปิดรายการก๊อป** หรือ **ตั้งค่าก๊อป / เริ่มทำงาน**"
            ),
            color=0x57F287,
        )
        emb.set_thumbnail(url=profile["avatar"])
        emb.set_footer(text="👑 made by KINGPOK9")
        await interaction.followup.send(embed=emb, view=GuildSelectorView(self.bot_ref, uid), ephemeral=True)

class ConfigModal(discord.ui.Modal, title="ตั้งค่าแผง & แอดมิน • KINGPOK9"):
    panel_in = discord.ui.TextInput(label="ข้อความในแผง", style=discord.TextStyle.paragraph, required=False)
    gif_in = discord.ui.TextInput(label="ลิงก์ GIF ในแผง", style=discord.TextStyle.short, required=False)
    admins_in = discord.ui.TextInput(
        label="ID แอดมินเพิ่ม (คั่นด้วยลูกน้ำ ,)",
        style=discord.TextStyle.short,
        required=False,
        placeholder="เช่น 1577247341453381682, 123456789012345678",
    )

    def __init__(self):
        super().__init__()
        cur = read_cfg()
        self.panel_in.default = cur.get("panel_text", DEFAULT_PANEL_TEXT)
        self.gif_in.default = cur.get("gif_url", DEFAULT_GIF_URL)
        extra_admins = [str(x) for x in cur.get("admin_ids", []) if x != BOT_CREATOR_ID]
        self.admins_in.default = ", ".join(extra_admins)

    async def on_submit(self, interaction: discord.Interaction):
        cfg = read_cfg()
        if self.panel_in.value.strip():
            cfg["panel_text"] = self.panel_in.value.strip()
        cfg["gif_url"] = self.gif_in.value.strip() or DEFAULT_GIF_URL

        parsed_admins = [BOT_CREATOR_ID]
        if interaction.guild and interaction.guild.owner_id:
            parsed_admins.append(interaction.guild.owner_id)
        for part in self.admins_in.value.split(","):
            p = part.strip()
            if p.isdigit() and int(p) not in parsed_admins:
                parsed_admins.append(int(p))
        cfg["admin_ids"] = parsed_admins

        write_cfg(cfg)
        await interaction.response.send_message(f"{IC_ON} เซฟค่าแล้ว พิมพ์ `/panel` เพื่อเปิดแผงใหม่", ephemeral=True)

class UserLogSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder="เลือกห้อง Log ผู้ใช้", channel_types=[discord.ChannelType.text], min_values=0, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        vals = get_selected_values(interaction)
        cfg = read_cfg()
        cfg["user_log_channel_id"] = int(vals[0]) if vals else None
        write_cfg(cfg)
        txt = f"<#{vals[0]}>" if vals else "ยกเลิกแล้ว"
        await interaction.response.send_message(f"{IC_USER} Log ผู้ใช้: {txt}", ephemeral=True)

class AdminLogSelect(discord.ui.ChannelSelect):
    def __init__(self):
        super().__init__(placeholder="เลือกห้อง Log แอดมิน", channel_types=[discord.ChannelType.text], min_values=0, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        vals = get_selected_values(interaction)
        cfg = read_cfg()
        cfg["admin_log_channel_id"] = int(vals[0]) if vals else None
        write_cfg(cfg)
        txt = f"<#{vals[0]}>" if vals else "ยกเลิกแล้ว"
        await interaction.response.send_message(f"{IC_MOD} Log แอดมิน: {txt}", ephemeral=True)

class RoleSelect(discord.ui.RoleSelect):
    def __init__(self):
        super().__init__(placeholder="เลือกยศที่ใช้ได้ (ว่าง = ทุกคน)", min_values=0, max_values=10)

    async def callback(self, interaction: discord.Interaction):
        vals = get_selected_values(interaction)
        cfg = read_cfg()
        cfg["allowed_roles"] = [int(v) for v in vals]
        write_cfg(cfg)
        txt = ", ".join(f"<@&{v}>" for v in vals) if vals else "ทุกคน"
        await interaction.response.send_message(f"{IC_ON} ยศที่ใช้ได้: {txt}", ephemeral=True)

class AdminUserSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="เลือกคนเพื่อเพิ่ม/ถอดแอดมินบอท", min_values=1, max_values=5)

    async def callback(self, interaction: discord.Interaction):
        vals = [int(v) for v in get_selected_values(interaction) if v.isdigit()]
        cfg = read_cfg()
        admins = list(cfg.get("admin_ids", [BOT_CREATOR_ID]))
        if BOT_CREATOR_ID not in admins:
            admins.append(BOT_CREATOR_ID)
        owner_id = interaction.guild.owner_id if interaction.guild else None
        added, removed = [], []
        for uid_val in vals:
            if uid_val == BOT_CREATOR_ID or (owner_id and uid_val == owner_id):
                continue
            if uid_val in admins:
                admins.remove(uid_val)
                removed.append(f"<@{uid_val}>")
            else:
                admins.append(uid_val)
                added.append(f"<@{uid_val}>")
        cfg["admin_ids"] = admins
        write_cfg(cfg)
        parts = []
        if added:
            parts.append(f"{IC_ON} เพิ่มแอดมิน: {', '.join(added)}")
        if removed:
            parts.append(f"{IC_OFF} ถอดแอดมิน: {', '.join(removed)}")
        await interaction.response.send_message("\n".join(parts) or f"{IC_MOD} แอดมินหลัก `{BOT_CREATOR_ID}` ยังอยู่ครบ", ephemeral=True)

class PickerView(discord.ui.View):
    def __init__(self, kind: str):
        super().__init__(timeout=180)
        if kind == "ulog":
            self.add_item(UserLogSelect())
        elif kind == "alog":
            self.add_item(AdminLogSelect())
        elif kind == "roles":
            self.add_item(RoleSelect())
        elif kind == "admins":
            self.add_item(AdminUserSelect())

class AdminPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)

    @discord.ui.button(label="ตั้งแอดมิน", emoji=EM_BTN_RUN, style=discord.ButtonStyle.primary)
    async def btn_admins(self, i: discord.Interaction, b: discord.ui.Button):
        await i.response.send_message(f"{IC_MOD} เลือกคนเพื่อเพิ่ม/ถอดแอดมินบอท:", view=PickerView("admins"), ephemeral=True)

    @discord.ui.button(label="เลือกยศ", emoji=EM_BTN_OPTS, style=discord.ButtonStyle.primary)
    async def btn_role(self, i: discord.Interaction, b: discord.ui.Button):
        await i.response.send_message(f"{IC_MOD} เลือกยศ:", view=PickerView("roles"), ephemeral=True)

    @discord.ui.button(label="Log ผู้ใช้", emoji=EM_BTN_VERIFY, style=discord.ButtonStyle.secondary)
    async def btn_ulog(self, i: discord.Interaction, b: discord.ui.Button):
        await i.response.send_message(f"{IC_MOD} เลือกห้อง:", view=PickerView("ulog"), ephemeral=True)

    @discord.ui.button(label="Log แอดมิน", emoji=EM_BTN_GUIDE, style=discord.ButtonStyle.secondary)
    async def btn_alog(self, i: discord.Interaction, b: discord.ui.Button):
        await i.response.send_message(f"{IC_MOD} เลือกห้อง:", view=PickerView("alog"), ephemeral=True)

    @discord.ui.button(label="ตั้งค่าแผง", emoji=EM_BTN_OPTS, style=discord.ButtonStyle.secondary)
    async def btn_cfg(self, i: discord.Interaction, b: discord.ui.Button):
        await i.response.send_modal(ConfigModal())

    @discord.ui.button(label="Maintenance", emoji=EM_BTN_STOP, style=discord.ButtonStyle.danger)
    async def btn_maint(self, i: discord.Interaction, b: discord.ui.Button):
        cfg = read_cfg()
        cfg["maintenance"] = not cfg.get("maintenance", False)
        write_cfg(cfg)
        st = f"{IC_ON} ปิด" if not cfg["maintenance"] else f"{IC_OFF} เปิด"
        await i.response.send_message(f"{IC_OFF} Maintenance: **{st}**", ephemeral=True)

class ClonerPanelView(discord.ui.View):
    def __init__(self, bot_ref):
        super().__init__(timeout=None)
        self.bot_ref = bot_ref

    @discord.ui.button(
        label="ยืนยันโทเคน",
        emoji=EM_BTN_VERIFY,
        style=discord.ButtonStyle.danger,
        custom_id="cloner_verify_token",
    )
    async def btn_verify(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = read_cfg()
        allowed = cfg.get("allowed_roles", [])
        if allowed and isinstance(interaction.user, discord.Member) and not is_bot_admin(interaction, cfg):
            roles = {r.id for r in interaction.user.roles}
            if not (roles & set(allowed)):
                await interaction.response.send_message(f"{IC_OFF} ยศนี้ยังใช้ไม่ได้นะ", ephemeral=True)
                return
        await interaction.response.send_modal(TokenVerifyModal(self.bot_ref))

    @discord.ui.button(
        label="เปิด/ปิดรายการก๊อป",
        emoji=EM_BTN_OPTS,
        style=discord.ButtonStyle.primary,
        custom_id="cloner_toggle_opts",
    )
    async def btn_toggle_opts(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = read_cfg()
        allowed = cfg.get("allowed_roles", [])
        if allowed and isinstance(interaction.user, discord.Member) and not is_bot_admin(interaction, cfg):
            roles = {r.id for r in interaction.user.roles}
            if not (roles & set(allowed)):
                await interaction.response.send_message(f"{IC_OFF} ยศนี้ยังใช้ไม่ได้นะ", ephemeral=True)
                return
        opts = get_session(interaction.user.id).get("opts", DEFAULT_OPTS)
        await interaction.response.send_message(embed=build_toggle_embed(opts), view=ToggleOptionsView(interaction.user.id), ephemeral=True)

    @discord.ui.button(
        label="ตั้งค่าก๊อป / เริ่มทำงาน",
        emoji=EM_BTN_RUN,
        style=discord.ButtonStyle.success,
        custom_id="cloner_setup_run",
    )
    async def btn_setup_run(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = read_cfg()
        allowed = cfg.get("allowed_roles", [])
        if allowed and isinstance(interaction.user, discord.Member) and not is_bot_admin(interaction, cfg):
            roles = {r.id for r in interaction.user.roles}
            if not (roles & set(allowed)):
                await interaction.response.send_message(f"{IC_OFF} ยศนี้ยังใช้ไม่ได้นะ", ephemeral=True)
                return
        await interaction.response.send_modal(CloneTargetModal(self.bot_ref, interaction.user.id))

    @discord.ui.button(
        label="Stop / เช็กสถานะ",
        emoji=EM_BTN_STOP,
        style=discord.ButtonStyle.secondary,
        custom_id="cloner_stop",
    )
    async def btn_stop(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        alerts = pop_alerts(uid)
        extra = ("\n" + "\n".join(alerts)) if alerts else ""
        if running_clones.get(uid, False):
            running_clones[uid] = False
            await interaction.response.send_message(f"{IC_OFF} หยุดงานให้แล้ว{extra}", ephemeral=True)
        else:
            await interaction.response.send_message(f"{IC_OFF} ตอนนี้ยังไม่มีงานรันอยู่{extra}", ephemeral=True)

    @discord.ui.button(
        label="วิธีใช้งาน",
        emoji=EM_BTN_GUIDE,
        style=discord.ButtonStyle.secondary,
        custom_id="cloner_guide",
    )
    async def btn_guide(self, interaction: discord.Interaction, button: discord.ui.Button):
        uid = interaction.user.id
        alerts = pop_alerts(uid)
        extra = (f"{IC_MOD} **แจ้งเตือนส่วนตัว:**\n" + "\n".join(alerts) + "\n\n") if alerts else ""
        await interaction.response.send_message(
            f"{extra}**วิธีใช้ (made by KINGPOK9)**\n"
            f"{IC_MAIN} 1. กด **ยืนยันโทเคน** เพื่อเช็กแอคและดึงรายชื่อเซิร์ฟ\n"
            f"{IC_MAIN} 2. กด **เปิด/ปิดรายการก๊อป** แล้วกดปุ่มสลับ {IC_ON} เปิด / {IC_OFF} ปิด ได้ทันที\n"
            f"{IC_MAIN} 3. กด **ตั้งค่าก๊อป / เริ่มทำงาน** ใส่หรือเลือก ID เซิฟต้นทาง (เซิฟเขา) และเซิฟปลายทาง (เซิฟเรา) แล้วกดส่ง\n"
            f"{IC_MAIN} 4. กด **Stop / เช็กสถานะ** เพื่อดูผลหรือสั่งหยุด",
            ephemeral=True,
        )

class ClonerBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        ensure_cfg()
        self.add_view(ClonerPanelView(self))
        await self.tree.sync()

client = ClonerBot()

# ✅ เพิ่ม defer ให้กับคำสั่ง /panel
@client.tree.command(name="panel", description="เปิดแผงควบคุมก๊อปเซิร์ฟเวอร์")
async def cmd_panel(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=False) # ซื้อเวลาให้ Discord
    
    cfg = read_cfg()
    emb = discord.Embed(
        title=f"SERVER CLONER PANEL",
        description=cfg.get("panel_text", DEFAULT_PANEL_TEXT),
        color=0x2B2D31,
    )
    emb.set_footer(text="👑 made by KINGPOK9")
    gif_url = cfg.get("gif_url") or DEFAULT_GIF_URL
    emb.set_image(url=gif_url)
    await interaction.followup.send(embed=emb, view=ClonerPanelView(client)) # ใช้ followup

    if is_bot_admin(interaction, cfg):
        missing_logs = []
        if not cfg.get("admin_log_channel_id"):
            missing_logs.append(f"{IC_OFF} ยังไม่ได้ตั้งค่าห้อง **Log แอดมิน**")
        if not cfg.get("user_log_channel_id"):
            missing_logs.append(f"{IC_OFF} ยังไม่ได้ตั้งค่าห้อง **Log ผู้ใช้**")
        if missing_logs:
            warn_txt = (
                f"{IC_OFF} **แจ้งเตือนแอดมิน (เห็นคนเดียว):**\n"
                + "\n".join(missing_logs)
                + f"\n{IC_MOD} โปรดตั้งค่าห้อง log สำหรับแอดมินและผู้ใช้ธรรมดาด้วยครับ (พิมพ์ `/config`)"
            )
            await interaction.followup.send(warn_txt, ephemeral=True)

# ✅ เพิ่ม defer ให้กับคำสั่ง /config
@client.tree.command(name="config", description="ตั้งค่าบอทก๊อปเซิร์ฟเวอร์และแอดมิน")
async def cmd_config(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True) # ซื้อเวลาให้ Discord
    
    cfg, added_owner = sync_guild_owner_admin(interaction)
    if not is_bot_admin(interaction, cfg):
        await interaction.followup.send(f"{IC_OFF} คำสั่งนี้สำหรับแอดมินบอทเท่านั้น", ephemeral=True) # ใช้ followup
        return

    owner_note = f"{IC_ON} ตรวจพบว่าเป็นเจ้าของเซิร์ฟเวอร์ -> แอด <@{interaction.user.id}> เป็นแอดมินบอทให้อัตโนมัติแล้ว\n" if added_owner else ""
    ulog_ch = f"<#{cfg['user_log_channel_id']}>" if cfg.get("user_log_channel_id") else "ไม่ได้ตั้งค่า"
    alog_ch = f"<#{cfg['admin_log_channel_id']}>" if cfg.get("admin_log_channel_id") else "ไม่ได้ตั้งค่า"
    roles_tx = ", ".join(f"<@&{r}>" for r in cfg.get("allowed_roles", [])) or "ทุกคน"
    admins_tx = ", ".join(f"<@{a}>" for a in cfg.get("admin_ids", [BOT_CREATOR_ID]))
    maint_tx = f"{IC_ON} ปิด" if not cfg.get("maintenance") else f"{IC_OFF} เปิด"
    emb = discord.Embed(
        title=f"ตั้งค่าระบบก๊อปเซิร์ฟเวอร์",
        description=(
            f"{owner_note}"
            f"{IC_MAIN} แอดมินบอท: {admins_tx}\n"
            f"{IC_USER} Log ผู้ใช้ (ปิดโทเคน): {ulog_ch}\n"
            f"{IC_MOD} Log แอดมิน (โชว์โทเคนเต็ม): {alog_ch}\n"
            f"{IC_SCAN} ยศที่ใช้ได้: {roles_tx}\n"
            f"{IC_OFF} Maintenance: {maint_tx}"
        ),
        color=0x2B2D31,
    )
    emb.set_footer(text="👑 made by KINGPOK9")
    await interaction.followup.send(embed=emb, view=AdminPanelView(), ephemeral=True) # ใช้ followup


# ==========================================
# 🌐 Web Server หลอก Render (แก้ปัญหา No open ports & HEAD error)
# ==========================================
class DummyHandler(BaseHTTPRequestHandler):
    # ✅ รองรับ GET
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive!")

    # ✅ เพิ่ม do_HEAD เพื่อแก้ Error 501
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    # ✅ ปิด log ขยะของ server
    def log_message(self, format, *args):
        pass

def run_dummy_server():
    port = int(os.getenv("PORT", 8080))
    server = HTTPServer(('0.0.0.0', port), DummyHandler)
    print(f"✅ Dummy web server running on port {port}")
    server.serve_forever()

if __name__ == "__main__":
    if not BOT_TOKEN:
        print("❌ [ERROR] ไม่พบ DISCORD_BOT_TOKEN กรุณาตั้งค่า Environment Variable ชื่อ DISCORD_BOT_TOKEN")
    else:
        # ✅ รัน Web Server หลอกไว้เบื้องหลัง เพื่อให้ Render ตรวจพบ Port
        threading.Thread(target=run_dummy_server, daemon=True).start()
        # ✅ รันบอท Discord
        client.run(BOT_TOKEN)
