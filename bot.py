import os
import discord
from discord.ext import commands, tasks
from discord import app_commands, ScheduledEvent
from dotenv import load_dotenv
import logging
import aiohttp
import pandas as pd
import sqlite3
import asyncio
from datetime import datetime, timezone

DB_PATH = "leaderboard.db"

def _db_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

async def db_init():
    def _init():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS event_state (id INTEGER PRIMARY KEY CHECK (id=1), active INTEGER NOT NULL, updated_at TEXT)")
        cur.execute("INSERT OR IGNORE INTO event_state (id, active, updated_at) VALUES (1, 0, ?)", (datetime.now(timezone.utc).isoformat(),))
        cur.execute("CREATE TABLE IF NOT EXISTS event_players (uuid TEXT PRIMARY KEY, player TEXT, xp_start REAL NOT NULL, xp_end REAL, xp_gained REAL, updated_at TEXT)")
        conn.commit()
        conn.close()
    await asyncio.to_thread(_init)

async def db_set_active(active: bool):
    def _set():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("UPDATE event_state SET active=?, updated_at=? WHERE id=1", (1 if active else 0, datetime.now(timezone.utc).isoformat()))
        conn.commit()
        conn.close()
    await asyncio.to_thread(_set)

async def db_is_active() -> bool:
    def _get():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("SELECT active FROM event_state WHERE id=1")
        row = cur.fetchone()
        conn.close()
        return bool(row["active"]) if row else False
    return await asyncio.to_thread(_get)

async def db_clear_players():
    def _clear():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("DELETE FROM event_players")
        conn.commit()
        conn.close()
    await asyncio.to_thread(_clear)

async def db_upsert_start(uuid: str, player: str, xp_start: float):
    def _upsert():
        conn = _db_conn()
        cur = conn.cursor()
        now = datetime.now(timezone.utc).isoformat()
        cur.execute(
            "INSERT INTO event_players (uuid, player, xp_start, xp_end, xp_gained, updated_at) VALUES (?, ?, ?, NULL, NULL, ?) "
            "ON CONFLICT(uuid) DO UPDATE SET player=excluded.player, updated_at=excluded.updated_at",
            (uuid, player, float(xp_start), now),
        )
        conn.commit()
        conn.close()
    await asyncio.to_thread(_upsert)

async def db_get_player_uuids():
    def _get():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("SELECT uuid FROM event_players")
        rows = cur.fetchall()
        conn.close()
        return [r["uuid"] for r in rows]
    return await asyncio.to_thread(_get)

async def db_update_end(uuid: str, xp_end: float):
    def _upd():
        conn = _db_conn()
        cur = conn.cursor()
        now = datetime.now(timezone.utc).isoformat()
        cur.execute("SELECT xp_start FROM event_players WHERE uuid=?", (uuid,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return
        xp_start = float(row["xp_start"])
        gained = float(xp_end) - xp_start
        if gained < 1:
            gained = 0.0
        cur.execute("UPDATE event_players SET xp_end=?, xp_gained=?, updated_at=? WHERE uuid=?", (float(xp_end), gained, now, uuid))
        conn.commit()
        conn.close()
    await asyncio.to_thread(_upd)

async def db_remove_not_in(uuids: set[str]):
    def _rm():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("SELECT uuid FROM event_players")
        existing = {r["uuid"] for r in cur.fetchall()}
        to_delete = list(existing - uuids)
        if to_delete:
            cur.executemany("DELETE FROM event_players WHERE uuid=?", [(u,) for u in to_delete])
        conn.commit()
        conn.close()
    await asyncio.to_thread(_rm)

async def db_leaderboard_rows():
    def _rows():
        conn = _db_conn()
        cur = conn.cursor()
        cur.execute("SELECT uuid, player, xp_start, COALESCE(xp_end, xp_start) AS xp_end, COALESCE(xp_gained, 0) AS xp_gained FROM event_players ORDER BY xp_gained DESC, player ASC")
        rows = cur.fetchall()
        conn.close()
        return [dict(r) for r in rows]
    return await asyncio.to_thread(_rows)

from datetime import datetime
from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo
EVENT_HOUR = 14
EVENT_MINUTE = 0
LOCAL_TZ = ZoneInfo("America/Toronto")
total_xp_required = [
    50, 125, 235, 395, 625, 955, 1425, 2095, 3045, 4385,
    6275, 8940, 12700, 17960, 25340, 35640, 50040, 70040, 97640, 135640,
    188140, 259640, 356640, 488640, 668640, 911640, 1239640, 1684640, 2284640, 3084640,
    4149640, 5559640, 7459640, 9959640, 13259640, 17559640, 23159640, 30359640, 39559640, 51559640,
    66559640, 85559640, 109559640, 139559640, 177559640, 225559640, 295559640, 360559640, 453559640, 569809640
]


load_dotenv()

token = os.getenv('DISCORD_TOKEN')
API = os.getenv("API")
handler = logging.FileHandler(filename='discord.log', encoding='utf-8', mode='w')
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guild_scheduled_events = True

#bot = MyBot(command_prefix='!', intents=intents)
bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    print("Bot is starting up...")
    bot.session = aiohttp.ClientSession()
    await db_init()
    #await bot.tree.sync()
    g = discord.Object(id=1392713525239091313)  
    bot.tree.copy_global_to(guild=g)
    await bot.tree.sync(guild=g)  # Sync commands with Discord
    half_hour_job.start()
    leaverRemover.start() 
    print(f"{bot.user.name} online")

@bot.event
async def on_close():
    print("Going dark")
    await bot.session.close()

async def close(self):
    print("Going black")
    await self.session.close()


@bot.command()
async def UUID(ctx):
    try:
        username = ctx.message.content.split()[1]
    except IndexError:
        await ctx.send("```Please provide a username.```")
        return
    async with bot.session.get(f"https://api.mojang.com/users/profiles/minecraft/{username}") as resp:
        if resp.status == 200:
            data = await resp.json()
            if data is None:
                return await ctx.send(f"```Username `{username}` not found.```")
            uuid = data.get("id")


            await ctx.send(uuid)
        else:
            return await ctx.send(f"```Username `{username}` not found.```")

@bot.command()
@commands.has_role("Strawberry Sovereign")
async def roles(ctx, member: discord.Member, username):
    if member is None:
        return await ctx.send("Invalid member or not found!")
    async with bot.session.get(f"https://api.mojang.com/users/profiles/minecraft/{username}") as resp:
        if resp.status == 200:
            data = await resp.json()
            if data is None:
                return await ctx.send(f"```Username `{username}` not found.```")
            uuid = data.get("id")
        else:
            return await ctx.send(f"```Could not find user {username}```")
    #await ctx.send(uuid)
    ################################################
    async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                               params={"uuid": uuid}, 
                               headers={"API-Key": API} ) as resp:

        if(resp.status >= 400):
            return await ctx.send("```Error! Hypixel is eating shit```")
        data = await resp.json()
        if(data["profiles"] is None):
            return 
        profiles = (data["profiles"])
        #print(profiles)
        #print(profiles.size())
    cataHold = 0
    totalCata = 0
    for p in profiles:
        member_data = p["members"].get(uuid)
        cata_xp = (
        member_data.get("dungeons", {})
                   .get("dungeon_types", {})
                   .get("catacombs", {})
                   .get("experience", 0)
    )
        totalCata += cata_xp
        if cataHold<cata_xp:
            cataHold = cata_xp
    Seedling = discord.utils.get(ctx.guild.roles, name="Strawberry Seedling")
    brawler = discord.utils.get(ctx.guild.roles, name="Strawbrawler")
    if(cataHold>=3084640):
        await ctx.send("```Seedling Role added```")
        await member.add_roles(Seedling)
    if(cataHold>=51559640):
        await ctx.send("```Brawler Role added```")
        await member.add_roles(brawler)
    if await db_is_active():
        await db_upsert_start(uuid, username, totalCata)
        rows = await db_leaderboard_rows()
        df = pd.DataFrame([{"UUID": r["uuid"], "Player": r["player"], "CatacombXpStart": r["xp_start"]} for r in rows])
        df.to_excel("STSCataEvent.xlsx", index=False)

@roles.error
async def roleError(ctx, error):
    if isinstance(error, commands.MissingRole):
        return await ctx.send("```Invalid Permision```")
    if isinstance(error, commands.MissingRequiredArgument):
        return await ctx.send("```Usage: !role (@user) (Minecraft IGN)```")
    if isinstance(error, commands.BadArgument):
        await ctx.send("```No user found in server```")

@bot.command()
async def hello(ctx):
    await ctx.send("```Hello```")
    print("Hello sent")

#########################################################################################
@bot.event
async def on_scheduled_event_update(before: discord.ScheduledEvent, after: discord.ScheduledEvent):
    logs = bot.get_channel(1393861275091472495) 
    ann = bot.get_channel(1392724260979474517)
    if before.status != after.status: 
        print("starting cata event")
        boo = await updateEvent()
        if(boo):
            await logs.send("```Catacombs event started```")
            await logs.send(file=discord.File("STSCataEvent.xlsx"))   
            await ann.send("```Catacombs event started```")
            await ann.send(file=discord.File("STSCataEvent.xlsx"))      
        print("es end")
    if before.status != after.status and after.status == discord.EventStatus.completed:
        print("Ending cata event")
        
        df = await endEvent()
        fileName = f"STSCataEvent{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        df.to_excel(fileName, index=False)
        dic= df.to_dict(orient="list")
        await logs.send(f"```{dic.get('Player')[0]} has won the event with {(dic.get('XpGained')[0]):,.2f} xp gained!```")
        await logs.send(file=discord.File(fileName))
        await ann.send(f"```{dic.get('Player')[0]} has won the event with {(dic.get('XpGained')[0]):,.2f} xp gained!```")
        await ann.send(file=discord.File(fileName))
        await db_set_active(False)
        await db_clear_players()
        os.remove("STSCataEvent.xlsx")
        await logs.send("```Event concluded```")
        print("ed end")

async def ca50(ctx: discord.Member, username):
    if username is None:
        return await ctx.send("Usage: !ca50(Minecraft IGN)")
    data = await get_json(
            bot,
            f"https://api.mojang.com/users/profiles/minecraft/{username}",
            # Important: Mojang does NOT want your Hypixel header; ensure it's not added
            headers={} if API else None
        )
    if data is None:
        return await ctx.send(f"```Username `{username}` not found.```")
    uuid = data.get("id")
    #await ctx.send(uuid)
    ################################################
    profiles_res = await get_json(bot, "https://api.hypixel.net/v2/skyblock/profiles", params={"uuid": uuid})
    profile = next(
    (p for p in profiles_res.get("profiles", []) if p.get("selected")),
    None
)
    if not profile:
        return await ctx.send(f"```No SkyBlock profiles found for `{username}`.```")
    
###########################################################################################################################################
  
def friFinder(now_local: datetime) -> datetime:
    days_ahead = (4 - now_local.weekday()) % 7
    now_local = datetime.now(LOCAL_TZ)
    candidate = (now_local + timedelta(days=days_ahead)).replace(hour=13,
    minute=59,
    second=0,
    microsecond=0
)
    if candidate <= now_local:
        candidate += timedelta(days=7)
    return candidate

def to_utc(dt_local: datetime) -> datetime:
    return dt_local.astimezone(ZoneInfo("UTC"))


@bot.command()
@commands.has_role("Strawberry Sovereign")
async def manevent(ctx, test):
    logs = bot.get_channel(1393861275091472495) 
    ann = bot.get_channel(1392724260979474517)
    if(test == "start"):
        state = True
    elif(test == "end"):
        state = False
    if state or not state: 
        print("starting cata event")
        boo = await updateEvent()
        if(boo):
            await logs.send("```Catacombs event started```")
            await logs.send(file=discord.File("STSCataEvent.xlsx"))   
            await ann.send("```Catacombs event started```")
            await ann.send(file=discord.File("STSCataEvent.xlsx"))      
        print("es end")
    if not state:
        print("Ending cata event")
        
        df = await endEvent()
        fileName = f"STSCataEvent{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        df.to_excel(fileName, index=False)
        dic= df.to_dict(orient="list")

        await logs.send(f"```{dic.get('Player')[0]} has won the event with {(dic.get('XpGained')[0]):,.2f} xp gained!```")
        await logs.send(file=discord.File(fileName))
        await ann.send(f"```{dic.get('Player')[0]} has won the event with {(dic.get('XpGained')[0]):,.2f} xp gained!```")
        await ann.send(file=discord.File(fileName))
        await db_set_active(False)
        await db_clear_players()
        os.remove("STSCataEvent.xlsx")
        await logs.send("```Event concluded```")
        print("ed end")



@bot.command()
async def leaderboard(ctx):
    logs = bot.get_channel(1393861275091472495)
    if not await db_is_active():
        return await logs.send("```No active event```")
    rows = await db_leaderboard_rows()
    leaderboard = "```Catacombs Event Leaderboard\\n"
    for i, r in enumerate(rows):
        leaderboard += f"{i+1}. {r['player']} - {float(r['xp_gained']):,.2f} xp\\n"
    leaderboard += "```"
    await ctx.send(leaderboard)

##########################################################################################
async def updateEvent():
    logs = bot.get_channel(1393861275091472495) 
    ann = bot.get_channel(1392724260979474517)
    boo = True
    if await db_is_active():
        boo = False
    else:
        await db_clear_players()
        await db_set_active(True)
    async with bot.session.get("https://api.hypixel.net/v2/guild?name=Small%20Time%20Strawberries", 
                            headers={"API-Key": API} ) as resp:
        if(resp.status >= 400):
            return await logs.send("```Error! Hypixel is eating shit```")
        data = await resp.json()
        guild = data.get("guild")
        members = guild.get("members", [])

        for user in members:
            uuid = user.get('uuid')
            async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                            params={"uuid": uuid}, 
                            headers={"API-Key": API} ) as _resp:
                if(_resp.status >= 400):
                    return await logs.send("```Error! Hypixel is eating shit```")
                _data = await _resp.json()
                if(_data["profiles"] is None):
                    return 
                profiles = (_data["profiles"])
                cataHold=0
                for p in profiles:
                    member_data = p["members"].get(uuid)
                    cata_xp = (
                    member_data.get("dungeons", {})
                            .get("dungeon_types", {})
                            .get("catacombs", {})
                            .get("experience", 0)
                )
                    cataHold += cata_xp
                newUUID = uuid.replace("-", "")

                async with bot.session.get(f"https://sessionserver.mojang.com/session/minecraft/profile/{newUUID}") as __resp:
                    IGN = (await __resp.json())
                    name = IGN.get("name")
                    await db_upsert_start(uuid, name, cataHold)

    rows = await db_leaderboard_rows()
    df = pd.DataFrame([{"UUID": r["uuid"], "Player": r["player"], "CatacombXpStart": r["xp_start"]} for r in rows])
    df.to_excel("STSCataEvent.xlsx", index=False)
    return boo


async def endEvent():
    logs = bot.get_channel(1393861275091472495) 
    ann = bot.get_channel(1392724260979474517)
    if not await db_is_active():
        return await logs.send("```No active event```")

    uuids = await db_get_player_uuids()
    for uuid in uuids:
        async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                            params={"uuid": uuid}, 
                            headers={"API-Key": API} ) as _resp:
            if(_resp.status >= 400):
                return await logs.send("```Error! Hypixel is eating shit```")
            _data = await _resp.json()
            if(_data["profiles"] is None):
                return 
            profiles = (_data["profiles"])
            cataHold=0
            for p in profiles:
                member_data = p["members"].get(uuid)
                cata_xp = (
                member_data.get("dungeons", {})
                        .get("dungeon_types", {})
                        .get("catacombs", {})
                        .get("experience", 0)
            )
                cataHold += cata_xp
            await db_update_end(uuid, cataHold)

    rows = await db_leaderboard_rows()
    df = pd.DataFrame([{
        "UUID": r["uuid"],
        "Player": r["player"],
        "CatacombXpStart": r["xp_start"],
        "CatacombXpEnd": r["xp_end"],
        "XpGained": r["xp_gained"],
    } for r in rows])
    _df = df.sort_values(by="XpGained", ascending=False)
    return _df


@tasks.loop(minutes=30)
async def half_hour_job():
    logs = bot.get_channel(1393861275091472495)  # replace with your channel ID
    if await db_is_active():
        await updateEvent()
        await endEvent()
        await logs.send("```auto-updated```")


@tasks.loop(hours=12, minutes=15)
async def leaverRemover():
    logs = bot.get_channel(1393861275091472495)  # replace with your channel ID
    if await db_is_active():
        async with bot.session.get("https://api.hypixel.net/v2/guild?name=Small%20Time%20Strawberries", 
                            headers={"API-Key": API} ) as resp:
            if(resp.status >= 400):
                return await logs.send("```Error! Hypixel is eating shit```")
            data = await resp.json()
            guild = data.get("guild")
            members = guild.get("members", [])
            uuids = {m.get("uuid") for m in members}

        await db_remove_not_in(uuids)
        rows = await db_leaderboard_rows()
        df = pd.DataFrame([{"UUID": r["uuid"], "Player": r["player"], "CatacombXpStart": r["xp_start"]} for r in rows])
        df.to_excel("STSCataEvent.xlsx", index=False)
        await logs.send("```Shitters removed```")


@bot.tree.command(name="leaderboard", description="Get the current Catacombs event leaderboard")
@app_commands.guild_only()
async def leaderboard(interaction: discord.Interaction):
    logs = bot.get_channel(1393861275091472495)
    if not await db_is_active():
        return await logs.send("```No active event```")
    rows = await db_leaderboard_rows()
    leaderboard = "```Catacombs Event Leaderboard\\n"
    for i, r in enumerate(rows):
        leaderboard += f"{i+1}. {r['player']} - {float(r['xp_gained']):,.2f} xp\\n"
    leaderboard += "```"
    await interaction.response.send_message(leaderboard)


'''
@bot.commands
def guildtop(ctx):
    async with bot.session.get("https://api.hypixel.net/v2/guild?name=Small%20Time%20Strawberries", 
                            headers={"API-Key": API} ) as resp:
        if(resp.status >= 400):
                return await logs.send("```Error! Hypixel is eating shit```")
            data = await resp.json()
            guild = data.get("guild")
            members = guild.get("members", [])
            uuids = [m.get("uuid") for m in members]
'''


@bot.tree.command(name="role", description="Gives roles")
@app_commands.default_permissions(administrator=True)#member: discord.Member, username
@app_commands.guild_only()
async def role(interaction: discord.Interaction, member: discord.Member, username:str):
    await interaction.response.defer()
    print(member)
    if(member is None):
        return await interaction.followup.send("Invalid member or not found!")
    if username is None:
        return await interaction.followup.send("Usage: /role (@user) (Minecraft IGN)")
    async with bot.session.get(f"https://api.mojang.com/users/profiles/minecraft/{username}") as resp:
        if resp.status == 200:
            data = await resp.json()
            if data is None:
                return await interaction.followup.send(f"```Username `{username}` not found.```")
            uuid = data.get("id")
        else:
            return await interaction.followup.send(f"```Could not find user {username}```")
    #await ctx.send(uuid)
    ################################################
    async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                               params={"uuid": uuid}, 
                               headers={"API-Key": API} ) as resp:

        if(resp.status >= 400):
            return await interaction.followup.send("```Error! Hypixel is eating shit```")
        data = await resp.json()
        if(data["profiles"] is None):
            return await interaction.followup.send("```No profiles found for this user```")
        profiles = (data["profiles"])
        #print(profiles)
        #print(profiles.size())
    cataHold = 0
    totalCata = 0
    for p in profiles:
        member_data = p["members"].get(uuid)
        cata_xp = (
        member_data.get("dungeons", {})
                   .get("dungeon_types", {})
                   .get("catacombs", {})
                   .get("experience", 0)
    )
        totalCata += cata_xp
        if cataHold<cata_xp:
            cataHold = cata_xp
    Seedling = discord.utils.get(interaction.guild.roles, name="Strawberry Seedling")
    brawler = discord.utils.get(interaction.guild.roles, name="Strawbrawler")
    picker = discord.utils.get(interaction.guild.roles, name="Patch Picker")
    if(cataHold>=51559640):
        await interaction.followup.send("```Patch Picker Role added\nSeedling Role added\nBrawler Role added```")
        await member.add_roles(brawler)
        await member.add_roles(Seedling)
        await member.add_roles(picker)
    elif(cataHold>=3084640):
        await interaction.followup.send("```Patch Picker Role added\nSeedling Role added```")
        await member.add_roles(Seedling)
        await member.add_roles(picker)
    else:
        await interaction.followup.send("```Patch Picker Role added```")
        await member.add_roles(picker)
    if await db_is_active():
        await db_upsert_start(uuid, username, totalCata)
        rows = await db_leaderboard_rows()
        df = pd.DataFrame([{"UUID": r["uuid"], "Player": r["player"], "CatacombXpStart": r["xp_start"]} for r in rows])
        df.to_excel("STSCataEvent.xlsx", index=False)

@role.error
async def test_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, commands.MissingRole):
        return await interaction.response.send_message("```Invalid Permision```")
    if isinstance(error, commands.MissingRequiredArgument):
        return await interaction.response.send_message("```Usage: !role (@user) (Minecraft IGN)```")
    if isinstance(error, commands.BadArgument):
        await interaction.response.send_message("```No user found in server```")
    else:
        await interaction.response.send_message("```An error occurred.```")

@bot.tree.command(name="promote", description="List of members to promote")
@app_commands.default_permissions(administrator=True)#member: discord.Member, username
@app_commands.guild_only()
async def promote(interaction: discord.Interaction):   
    await interaction.response.defer()
    string = ""
    logs = bot.get_channel(1393861275091472495)
    async with bot.session.get("https://api.hypixel.net/v2/guild?name=Small%20Time%20Strawberries", 
                            headers={"API-Key": API} ) as resp:
        if(resp.status >= 400):
            return await logs.send("```Error! Hypixel is eating shit```")
        data = await resp.json()
        guild = data.get("guild")
        members = guild.get("members", [])
        for m in members:
            rank = m.get("rank")
            if(not(rank == "Patch Picker" or rank == "StrawbrySeedling")):
                continue
            uuids = m.get("uuid")
            async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                               params={"uuid": uuids}, 
                               headers={"API-Key": API} ) as _resp:
                if(resp.status >= 400):
                    return await logs.send("```Error! Hypixel is eating shit```")
                _data = await _resp.json()
                if(_data["profiles"] is None):
                    return await logs.send("```No profiles found for this user```")
                profiles = (_data["profiles"])
                cataHold = 0
                for p in profiles:
                    member_data = p["members"].get(uuids)
                    print(2)
                    cata_xp = (
                    member_data.get("dungeons", {})
                            .get("dungeon_types", {})
                            .get("catacombs", {})
                            .get("experience", 0)
                )
                    if cataHold<cata_xp:
                        cataHold = cata_xp   
                newUUID = uuids.replace("-", "")

                async with bot.session.get(f"https://sessionserver.mojang.com/session/minecraft/profile/{newUUID}") as __resp:
                    IGN = (await __resp.json())
                    name = IGN.get("name")
                if(cataHold>=51559640 and (rank == "StrawbrySeedling" or rank =="Patch Picker")):

                    string += f"{name} -> Strawbrawler\n"
                elif(cataHold>=3084640 and (rank =="Patch Picker")):
                    string += f"{name} -> Strawberry Seedling\n"
        await interaction.followup.send(f"```{string}```")

@bot.tree.command(name="gtop", description="List of members to promote")
@app_commands.default_permissions(administrator=True)#member: discord.Member, username
@app_commands.guild_only()
async def gtop(interaction: discord.Interaction): 
    await interaction.response.defer()
    string = ""
    lst = []
    logs = bot.get_channel(1393861275091472495)
    async with bot.session.get("https://api.hypixel.net/v2/guild?name=Small%20Time%20Strawberries", 
                            headers={"API-Key": API} ) as resp:
        if(resp.status >= 400):
            return await logs.send("```Error! Hypixel is eating shit```")
        data = await resp.json()
        guild = data.get("guild")
        members = guild.get("members", [])
        for m in members:
            uuids = m.get("uuid")
            async with bot.session.get("https://api.hypixel.net/v2/skyblock/profiles", 
                               params={"uuid": uuids}, 
                               headers={"API-Key": API} ) as _resp:
                if(resp.status >= 400):
                    return await logs.send("```Error! Hypixel is eating shit```")
                _data = await _resp.json()
                if(_data["profiles"] is None):
                    return await logs.send("```No profiles found for this user```")
                profiles = (_data["profiles"])
                cataHold = 0
                for p in profiles:
                    member_data = p["members"].get(uuids)
                    print(2)
                    cata_xp = (
                    member_data.get("dungeons", {})
                            .get("dungeon_types", {})
                            .get("catacombs", {})
                            .get("experience", 0)
                )
                    if cataHold<cata_xp:
                        cataHold = cata_xp
                lst.append((uuids, cataHold))
        _lst = sorted(lst, key=lambda item: item[1], reverse=True)
        for i in range(10):
            async with bot.session.get(f"https://sessionserver.mojang.com/session/minecraft/profile/{_lst[i][0]}") as __resp:
                IGN = (await __resp.json())
                name = IGN.get("name")
                string += f"{i+1}. {name} - {_lst[i][1]:,} xp\n"
        
        await interaction.followup.send(f"```{string}```")






































































bot.run(token, log_handler=handler, log_level=logging.DEBUG)


