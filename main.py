import os
import discord
from discord.ext import commands, tasks
from discord import app_commands
import asyncio
import random
from datetime import datetime, timezone, timedelta
from database import Database
from keep_alive import keep_alive
import json
import re

# Start keep-alive server for Replit
keep_alive()

intents = discord.Intents.all()
bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)
db = Database()

# Check for Discord token
DISCORD_TOKEN = os.getenv('DISCORD_TOKEN')
if not DISCORD_TOKEN:
    print("ERROR: DISCORD_TOKEN environment variable not set!")
    print("Please set your Discord bot token in the Secrets tab.")
    exit(1)

# Global error handler to prevent crashes
@bot.event
async def on_error(event, *args, **kwargs):
    print(f"Bot error in {event}: {args}")
    # Don't crash the bot, just log the error

COLORS = {
    'red': 0xFF0000,  # Changed to proper red hex for mod logs
    'green': 0x00FF7F,
    'blue': 0x5865F2,
    'yellow': 0xFFD700,
    'purple': 0x800080,
    'pink': 0xFF69B4,
    'orange': 0xFFAA00
}

EMOJIS = {
    'wave': '👋',
    'trophy': '🏆',
    'party': '🎉',
    'chart': '📊',
    'arrow_up': '⬆️',
    'arrow_down': '⬇️',
    'gift': '🎁',
    'tada': '🎊',
    'ticket': '🎫',
    'check': '✅',
    'cross': '❌',
    'warning': '⚠️'
}

TICKET_CHANNEL_ID = 1378977750676803610  # Your ticket channel ID

# Available commands for permission management
AVAILABLE_COMMANDS = [
    'invites', 'claimcheck', 'addclaims', 'removeclaims', 'leaderboard', 'syncinvites',
    'promote', 'demote', 'setstafflog', 'testwelcome',
    'gcreate', 'glist', 'gend', 'greroll', 'ping',
    'setwelcome', 'setmodlogs', 'addcmdperm', 'removecmdperm', 'listcmdperm'
]

# Invite cache for tracking
invite_cache = {}

# Track processed member joins to prevent duplicates
processed_joins = set()

# Giveaway storage
giveaways = {}

# Pingable roles
PINGABLE_ROLES = ["Quickdrop Ping", "Giveaway Ping", "Server Booster"]

# Moderation choices
MUTE_REASONS = [
    app_commands.Choice(name='Spamming', value='spamming'),
    app_commands.Choice(name='Toxicity', value='toxicity'),
    app_commands.Choice(name='Racism', value='racism'),
    app_commands.Choice(name='Threatening', value='threatening'),
    app_commands.Choice(name='Advertising', value='advertising'),
]

BAN_REASONS = [
    app_commands.Choice(name='Ban Evading', value='ban_evading'),
    app_commands.Choice(name='Doxxing', value='doxxing'),
    app_commands.Choice(name='DDoS Attack', value='ddos_attack'),
    app_commands.Choice(name='Inappropriate Profile', value='inappropriate_profile'),
    app_commands.Choice(name='NSFW', value='nsfw'),
]

MUTE_DURATIONS = {
    'spamming': timedelta(minutes=15),
    'racism': timedelta(days=3),
    'toxicity': timedelta(minutes=30),
    'threatening': timedelta(days=7),
    'advertising': timedelta(days=1),
}

# Helper functions
async def cache_invites(guild):
    """Cache all invites for a guild"""
    try:
        invites = await guild.invites()
        invite_cache[guild.id] = {invite.code: invite.uses for invite in invites}
    except discord.Forbidden:
        print(f"Missing permissions to get invites for {guild.name}")
        invite_cache[guild.id] = {}

async def update_invites(guild):
    """Update invite cache for a guild"""
    try:
        invites = await guild.invites()
        invite_cache[guild.id] = {invite.code: invite.uses for invite in invites}
    except discord.Forbidden:
        print(f"Missing permissions to get invites for {guild.name}")

async def get_staff_role(guild):
    """Get the Staff Team role"""
    return discord.utils.get(guild.roles, name="Staff Team")

def has_staff_or_above(member):
    """Check if member has staff role or above"""
    staff_role = discord.utils.get(member.guild.roles, name="Staff Team")
    return staff_role and staff_role in member.roles

class GiveawayView(discord.ui.View):
    def __init__(self, giveaway_id):
        super().__init__(timeout=None)
        self.giveaway_id = giveaway_id

    @discord.ui.button(label="🎉 Join Giveaway", style=discord.ButtonStyle.primary, custom_id="join_giveaway")
    async def join_giveaway(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.giveaway_id not in giveaways:
            await interaction.response.send_message("❌ This giveaway has ended.", ephemeral=True)
            return

        user_id = interaction.user.id
        if user_id in giveaways[self.giveaway_id]["entries"]:
            giveaways[self.giveaway_id]["entries"].remove(user_id)
            await interaction.response.send_message("❌ You have left the giveaway!", ephemeral=True)
        else:
            giveaways[self.giveaway_id]["entries"].add(user_id)
            await interaction.response.send_message("✅ You have joined the giveaway!", ephemeral=True)

        save_giveaways(interaction.guild.id)

class GiveawayModal(discord.ui.Modal):
    def __init__(self, interaction):
        super().__init__(title="Create Giveaway")
        self.interaction = interaction

    prize = discord.ui.TextInput(label="Prize", placeholder="What are you giving away?", max_length=256)
    duration = discord.ui.TextInput(label="Duration", placeholder="e.g., 1d2h30m (days, hours, minutes)", max_length=20)
    winners = discord.ui.TextInput(label="Number of Winners", placeholder="How many winners?", max_length=3)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            duration_seconds = parse_duration(self.duration.value)
            if not duration_seconds:
                await interaction.response.send_message("❌ Invalid duration format. Use format like '1d2h30m'.", ephemeral=True)
                return

            winner_count = int(self.winners.value)
            if winner_count < 1:
                await interaction.response.send_message("❌ Must have at least 1 winner.", ephemeral=True)
                return

            end_time = datetime.now(timezone.utc) + timedelta(seconds=duration_seconds)
            giveaway_id = len(giveaways) + 1

            embed = create_giveaway_embed(
                self.prize.value,
                end_time,
                interaction.user,
                0,
                winner_count
            )

            view = GiveawayView(giveaway_id)
            await interaction.response.send_message(embed=embed, view=view)
            message = await interaction.original_response()

            giveaways[giveaway_id] = {
                "prize": self.prize.value,
                "winners": winner_count,
                "end_time": end_time,
                "host": interaction.user.id,
                "channel": interaction.channel.id,
                "message": message,
                "entries": set()
            }

            save_giveaways(interaction.guild.id)
            bot.loop.create_task(update_giveaway_message(giveaway_id))

        except ValueError:
            await interaction.response.send_message("❌ Invalid number of winners.", ephemeral=True)
        except Exception as e:
            print(f"Error creating giveaway: {e}")
            await interaction.response.send_message("❌ An error occurred while creating the giveaway.", ephemeral=True)

def get_invite_file(guild_id: int) -> str:
    return f"invites_{guild_id}.json"

def load_invite_data(guild_id: int):
    file = get_invite_file(guild_id)
    if os.path.exists(file):
        with open(file, "r") as f:
            return {int(k): v for k, v in json.load(f).items()}
    return {}

def save_invite_data(guild_id: int, data: dict):
    file = get_invite_file(guild_id)
    with open(file, "w") as f:
        json.dump(data, f, indent=4)

def get_settings_path(guild_id):
    os.makedirs("server_data", exist_ok=True)
    return f"server_data/{guild_id}_settings.json"

def get_invite_data_path(guild_id):
    os.makedirs("server_data", exist_ok=True)
    return f"server_data/{guild_id}_invites.json"

def get_members_data_path(guild_id):
    os.makedirs("server_data", exist_ok=True)
    return f"server_data/{guild_id}_members.json"

def save_setting(guild_id, key, value):
    path = get_settings_path(guild_id)
    data = {}
    if os.path.exists(path):
        with open(path, "r") as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError:
                data = {}
    data[key] = value
    with open(path, "w") as f:
        json.dump(data, f, indent=4)

def load_setting(guild_id, key):
    path = get_settings_path(guild_id)
    if os.path.exists(path):
        with open(path, "r") as f:
            try:
                data = json.load(f)
                return data.get(key)
            except json.JSONDecodeError:
                return None
    return None

def load_invite_counts(guild_id):
    path = get_invite_data_path(guild_id)
    if os.path.exists(path):
        with open(path, "r") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}
    return {}

def save_invite_counts(guild_id, data):
    path = get_invite_data_path(guild_id)
    with open(path, "w") as f:
        json.dump(data, f, indent=4)

def load_members_data(guild_id):
    path = get_members_data_path(guild_id)
    if os.path.exists(path):
        with open(path, "r") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {}
    return {}

def save_members_data(guild_id, data):
    path = get_members_data_path(guild_id)
    with open(path, "w") as f:
        json.dump(data, f, indent=4)

def parse_duration(duration: str):
    total = 0
    num = ""
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    for c in duration:
        if c.isdigit():
            num += c
        elif c in units and num:
            total += int(num) * units[c]
            num = ""
        else:
            return None
    return total if total > 0 else None

def parse_duration_moderation(duration_str):
    pattern = r'((?P<days>\d+)d)?((?P<hours>\d+)h)?((?P<minutes>\d+)m)?((?P<seconds>\d+)s)?'
    match = re.fullmatch(pattern, duration_str)
    if not match:
        raise ValueError("Invalid duration format. Use '1d2h30m'.")
    time_params = {k: int(v) for k, v in match.groupdict(default='0').items()}
    return timedelta(**time_params)

def get_moderation_log_channel(guild: discord.Guild):
    path = f"server_data/{guild.id}_settings.json"
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r") as f:
            data = json.load(f)
            log_channel_id = data.get("modlog_channel")
            if log_channel_id:
                return guild.get_channel(log_channel_id)
    except Exception as e:
        print(f"[ERROR] Failed to load moderation log channel: {e}")
    return None

def create_giveaway_embed(prize, end_time, host, entries, winners):
    ts = int(end_time.timestamp())
    embed = discord.Embed(
        title=f"{prize}",
        description=(
            f"Hosted by: {host.mention}\n"
            f"Entries: {entries}\n"
            f"Winners: {winners}\n"
            f"Time: <t:{ts}:R>"
        ),
        color=discord.Color.red()
    )
    return embed

def save_giveaways(guild_id):
    path = os.path.join("giveaway", f"{guild_id}.json")
    os.makedirs("giveaway", exist_ok=True)
    to_save = {}
    for gid, g in giveaways.items():
        if bot.get_channel(g["channel"]):
            to_save[gid] = {
                "prize": g["prize"],
                "winners": g["winners"],
                "end_time": g["end_time"].isoformat(),
                "host": g["host"],
                "channel": g["channel"],
                "message": g["message"].id,
                "entries": list(g["entries"])
            }
    with open(path, "w") as f:
        json.dump(to_save, f, indent=4)

async def load_giveaways():
    await bot.wait_until_ready()
    for fn in os.listdir("giveaway"):
        if not fn.endswith(".json"): continue
        guild_id = int(fn[:-5])
        path = os.path.join("giveaway", fn)
        with open(path) as f:
            data = json.load(f)
        guild = bot.get_guild(guild_id)
        if not guild: continue
        for gid_str, g in data.items():
            gid = int(gid_str)
            channel = guild.get_channel(g["channel"])
            if not channel: continue
            try:
                message = await channel.fetch_message(g["message"])
            except discord.NotFound:
                continue

            end_time = datetime.fromisoformat(g["end_time"])
            entries = set(g.get("entries", []))

            giveaways[gid] = {
                "prize": g["prize"],
                "winners": g["winners"],
                "end_time": end_time,
                "host": g["host"],
                "channel": g["channel"],
                "message": message,
                "entries": entries
            }
            view = GiveawayView(gid)
            await message.edit(view=view)
            bot.loop.create_task(update_giveaway_message(gid))

async def update_giveaway_message(gid: int):
    while gid in giveaways:
        g = giveaways[gid]
        now = datetime.now(timezone.utc)
        if now >= g["end_time"]:
            return await end_giveaway(gid)
        host_member = (
            g["message"].guild.get_member(g["host"]) or bot.get_user(g["host"])
        )
        embed = create_giveaway_embed(
            g["prize"],
            g["end_time"],
            host_member,
            len(g["entries"]),
            g["winners"]
        )
        try:
            await g["message"].edit(embed=embed)
        except:
            pass
        await asyncio.sleep(10)

async def end_giveaway(gid: int):
    g = giveaways.pop(gid, None)
    if not g:
        return

    channel = bot.get_channel(g["channel"])
    participants = list(g["entries"])
    host_user = channel.guild.get_member(g["host"]) or bot.get_user(g["host"])

    # Determine ticket channel from /logs settings
    settings_path = f"server_data/{channel.guild.id}_settings.json"
    ticket_channel = None
    if os.path.exists(settings_path):
        try:
            with open(settings_path) as sf:
                settings_data = json.load(sf)
            ch_id = settings_data.get("giveaway_log")
            if ch_id:
                ticket_channel = f"<#{ch_id}>"
        except Exception:
            pass
    ticket_channel = ticket_channel or "#open_ticket_channel"

    win_embed = discord.Embed(
        title=" 🎉 Congratulations!",
        color=discord.Color.red()
    )

    desc_lines = [f"**Prize:** {g['prize']}"]
    winner_mentions = []

    if participants:
        winners = random.sample(participants, min(len(participants), g['winners']))
        for uid in winners:
            user = channel.guild.get_member(uid) or await bot.fetch_user(uid)
            if user:
                winner_mentions.append(user.mention)
        desc_lines.append(f"**Winner(s):** {', '.join(winner_mentions)}")
    else:
        desc_lines.append("**Winner(s):** No valid entries.")

    desc_lines.append(f"**Hosted by:** {host_user.mention}")
    desc_lines.append("\n--------------------------")
    desc_lines.append(f"- Open a ticket in {ticket_channel}")
    desc_lines.append("- Please take a screenshot of this message and send it in your claim ticket!")

    win_embed.description = "\n".join(desc_lines)

    # Send the ping and embed together
    if winner_mentions:
        await channel.send(content= "🎉" + " ".join(winner_mentions), embed=win_embed)
    else:
        await channel.send(embed=win_embed)

    save_giveaways(channel.guild.id)

async def send_moderation_log(interaction, title, user, reason, proof=None):
    channel = get_moderation_log_channel(interaction.guild)
    if not channel:
        return
    embed = discord.Embed(title=title, color=discord.Color.red())
    embed.set_thumbnail(url=interaction.guild.icon.url if interaction.guild.icon else discord.Embed.Empty)
    embed.add_field(name="User", value=f"{user.mention} ({user.id})", inline=False)
    embed.add_field(name="Moderator", value=interaction.user.mention, inline=False)
    embed.add_field(name="Reason", value=reason, inline=False)
    if proof:
        embed.set_image(url=proof.url)
    await channel.send(embed=embed)

# --- MODERATION EVENT HANDLERS ---
@bot.event
async def on_message_edit(before, after):
    """Handle message edits for mod logs - EXACT format from screenshots"""
    try:
        if before.author.bot:
            return
            
        mod_log_channel_id = load_setting(before.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = before.guild.get_channel(mod_log_channel_id)
            if mod_channel and before.content != after.content:
                # EXACT format from screenshot: "Message Edited in # 💙 | chat Jump to Message"
                description = f"**Message Edited in** {before.channel.mention} [Jump to Message]({after.jump_url})\n\n"
                description += f"**Before**\n{before.content}\n\n"
                description += f"**after**\n{after.content}\n\n"
                description += f"User ID: {before.author.id} • {datetime.now().strftime('Today at %-I:%M %p')}"
                
                embed = discord.Embed(
                    title=f"{before.author.display_name}",
                    description=description,
                    color=0xFF0000  # Red color like screenshots
                )
                embed.set_author(name=before.author.display_name, icon_url=before.author.display_avatar.url)
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in message edit: {e}")

@bot.event
async def on_message_delete(message):
    """Handle message deletions for mod logs - EXACT format from screenshots"""
    try:
        if message.author.bot:
            return
            
        mod_log_channel_id = load_setting(message.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = message.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                # EXACT format from screenshot: "Message sent by @Founder | Wrridish Deleted in # 💎 | logs"
                description = f"**Message sent by** {message.author.mention} **Deleted in** {message.channel.mention}\n"
                description += f"{message.content}\n\n"
                description += f"Author: {message.author.id} | Message ID: {message.id} • {datetime.now().strftime('Today at %-I:%M %p')}"
                
                embed = discord.Embed(
                    title=f"{message.author.display_name}",
                    description=description,
                    color=0xFF0000  # Red color like screenshots
                )
                embed.set_author(name=message.author.display_name, icon_url=message.author.display_avatar.url)
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in message delete: {e}")

@bot.event
async def on_member_update(before, after):
    """Handle member updates (role changes, nickname changes) for mod logs"""
    try:
        mod_log_channel_id = load_setting(after.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = after.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                changes = []
                
                # Check nickname changes
                if before.nick != after.nick:
                    old_nick = before.nick or before.name
                    new_nick = after.nick or after.name
                    changes.append(f"Nickname: {old_nick} -> {new_nick}")
                
                # Check role changes
                added_roles = set(after.roles) - set(before.roles)
                removed_roles = set(before.roles) - set(after.roles)
                
                if added_roles:
                    role_names = [role.mention for role in added_roles]
                    changes.append(f"Roles Added: {', '.join(role_names)}")
                
                if removed_roles:
                    role_names = [role.mention for role in removed_roles]
                    changes.append(f"Roles Removed: {', '.join(role_names)}")
                
                if changes:
                    embed = discord.Embed(
                        title="Member Updated",
                        description=f"{after.mention}\n\n" + "\n".join(changes) + f"\n\nID: {after.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                        color=0xFF0000,  # Red color
                        timestamp=datetime.now(timezone.utc)
                    )
                    embed.set_author(name=after.name, icon_url=after.display_avatar.url)
                    await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in member update: {e}")

@bot.event
async def on_member_ban(guild, user):
    """Handle member bans for mod logs"""
    try:
        mod_log_channel_id = load_setting(guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Member Banned",
                    description=f"{user.mention} {user.name}\n\nID: {user.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                embed.set_author(name=user.name, icon_url=user.display_avatar.url)
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in member ban: {e}")

@bot.event
async def on_member_unban(guild, user):
    """Handle member unbans for mod logs"""
    try:
        mod_log_channel_id = load_setting(guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Member Unbanned",
                    description=f"{user.mention} {user.name}\n\nID: {user.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                embed.set_author(name=user.name, icon_url=user.display_avatar.url)
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in member unban: {e}")

@bot.event
async def on_guild_channel_create(channel):
    """Handle channel creation for mod logs"""
    try:
        mod_log_channel_id = load_setting(channel.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = channel.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Channel Created",
                    description=f"Channel: {channel.mention}\nName: #{channel.name}\nType: {channel.type}\n\nID: {channel.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in channel create: {e}")

@bot.event
async def on_guild_channel_delete(channel):
    """Handle channel deletion for mod logs"""
    try:
        mod_log_channel_id = load_setting(channel.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = channel.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Channel Deleted",
                    description=f"Channel Name: #{channel.name}\nType: {channel.type}\n\nID: {channel.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in channel delete: {e}")

@bot.event
async def on_guild_channel_update(before, after):
    """Handle channel updates for mod logs - EXACT format from screenshots"""
    try:
        mod_log_channel_id = load_setting(after.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = after.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                # Check what changed
                changes = []
                if before.name != after.name:
                    changes.append(f"Name changed: #{before.name} -> #{after.name}")
                
                if changes:
                    # EXACT format from screenshot: "Channel Updated" with "# 🔵1invite was changed:"
                    description = f"# {after.mention} was changed:\n\n"
                    description += "\n".join(changes) + "\n\n"
                    description += f"ID: {after.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}"
                    
                    embed = discord.Embed(
                        title="Channel Updated",
                        description=description,
                        color=0xFF0000  # Red color like screenshots
                    )
                    await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in channel update: {e}")

@bot.event
async def on_guild_role_create(role):
    """Handle role creation for mod logs"""
    try:
        mod_log_channel_id = load_setting(role.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = role.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Role Created",
                    description=f"Role: {role.mention}\nName: {role.name}\n\nID: {role.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in role create: {e}")

@bot.event
async def on_guild_role_delete(role):
    """Handle role deletion for mod logs"""
    try:
        mod_log_channel_id = load_setting(role.guild.id, "modlog_channel")
        if mod_log_channel_id:
            mod_channel = role.guild.get_channel(mod_log_channel_id)
            if mod_channel:
                embed = discord.Embed(
                    title="Role Deleted",
                    description=f"Role Name: {role.name}\n\nID: {role.id} • {datetime.now().strftime('%-m/%-d/%y, %-I:%M %p')}",
                    color=0xFF0000,  # Red color like screenshots
                    timestamp=datetime.now(timezone.utc)
                )
                await mod_channel.send(embed=embed)
    except Exception as e:
        print(f"Error in role delete: {e}")

# --- BOT EVENTS ---
@bot.event
async def on_ready():
    """Bot startup event"""
    print(f"{bot.user.name}#{bot.user.discriminator} has connected to Discord!")
    print(f"Bot is in {len(bot.guilds)} guilds")

    # Initialize database
    await db.create_tables()

    # Sync slash commands
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} command(s)")
    except Exception as e:
        print(f"Failed to sync commands: {e}")

    # Cache invites for all guilds and verify settings
    for guild in bot.guilds:
        await cache_invites(guild)
        await update_invites(guild)
        print(f"Cached invites for {guild.name}")

        # Load and verify settings from JSON files (persistent storage)
        settings_path = f"server_data/{guild.id}_settings.json"
        if os.path.exists(settings_path):
            with open(settings_path, "r") as f:
                try:
                    settings = json.load(f)
                    if settings.get('welcome_channel'):
                        channel = guild.get_channel(settings['welcome_channel'])
                        print(f"✅ Welcome channel loaded: #{channel.name if channel else 'DELETED'}")
                    if settings.get('modlog_channel'):
                        channel = guild.get_channel(settings['modlog_channel'])
                        print(f"✅ Mod log channel loaded: #{channel.name if channel else 'DELETED'}")
                    if settings.get('stafflog_channel'):
                        channel = guild.get_channel(settings['stafflog_channel'])
                        print(f"✅ Staff log channel loaded: #{channel.name if channel else 'DELETED'}")
                except json.JSONDecodeError:
                    print(f"⚠️ Corrupted settings file for {guild.name}")
        else:
            print(f"⚠️ No settings found for {guild.name}")

    # Load giveaways
    os.makedirs("giveaway", exist_ok=True)
    bot.loop.create_task(load_giveaways())

@bot.event
async def on_guild_join(guild):
    """Cache invites when bot joins a new guild"""
    await cache_invites(guild)
    await update_invites(guild)

@bot.event
async def on_invite_create(invite):
    """Update cache when new invite is created"""
    if invite.guild.id in invite_cache:
        invite_cache[invite.guild.id][invite.code] = 0
    await db.upsert_invite_code(invite.code, invite.guild.id, invite.inviter.id if invite.inviter else None, 0, invite.max_uses)
    await update_invites(invite.guild)

@bot.event
async def on_invite_delete(invite):
    """Update cache when invite is deleted"""
    if invite.guild.id in invite_cache and invite.code in invite_cache[invite.guild.id]:
        del invite_cache[invite.guild.id][invite.code]
    await update_invites(invite.guild)

@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild
    inviter = "Unknown"
    inviter_id = None

    try:
        before = invite_cache.get(guild.id, [])
        after = await guild.invites()
        for old in before:
            for new in after:
                if old.code == new.code and new.uses > old.uses:
                    inviter = new.inviter.mention
                    inviter_id = new.inviter.id
                    break
    except Exception as e:
        print(f"Error checking invites: {e}")

    await update_invites(guild)

    members_data = load_members_data(guild.id)
    invite_data = load_invite_counts(guild.id)

    now = datetime.now(timezone.utc)
    account_age = now - member.created_at
    is_fake = account_age < timedelta(days=7)

    if inviter_id and str(member.id) not in members_data:
        if str(inviter_id) not in invite_data:
            invite_data[str(inviter_id)] = {"joined": 0, "left": 0, "fake": 0}

        if is_fake:
            invite_data[str(inviter_id)]["fake"] = invite_data[str(inviter_id)].get("fake", 0) + 1
        else:
            invite_data[str(inviter_id)]["joined"] += 1

        members_data[str(member.id)] = {"inviter_id": inviter_id, "fake": is_fake}
        save_invite_counts(guild.id, invite_data)

    role_id = load_setting(guild.id, "join_role")
    role = guild.get_role(role_id) if role_id else None
    if role:
        try:
            await member.add_roles(role, reason="Auto-assigned join role")
        except discord.Forbidden:
            print(f"Missing permissions to assign role {role.name} in {guild.name}")
        members_data[str(member.id)] = {"inviter_id": inviter_id, "fake": is_fake, "role": role.name}

    save_members_data(guild.id, members_data)

    channel_id = load_setting(guild.id, "welcome_channel")
    if channel_id:
        channel = guild.get_channel(channel_id)
        if channel:
            description = f"Welcome to **{guild.name}**, {member.mention}!\nInvited by: {inviter}"
            if is_fake:
                description += "\n⚠️ Account is new (< 7 days old) — counted as a fake invite."
            embed = discord.Embed(
                title="🎉 Welcome!",
                description=description,
                color=discord.Color.red()
            )
            embed.set_thumbnail(url=member.avatar.url if member.avatar else member.default_avatar.url)
            embed.set_footer(text=f"Member #{len(guild.members)}")
            try:
                await channel.send(embed=embed)
            except discord.Forbidden:
                print(f"Missing permissions to send welcome message in {channel.name}")

@bot.event
async def on_member_remove(member: discord.Member):
    guild = member.guild
    members_data = load_members_data(guild.id)
    invite_data = load_invite_counts(guild.id)

    member_info = members_data.pop(str(member.id), None)
    if member_info and "inviter_id" in member_info:
        inviter_id = member_info["inviter_id"]
        if str(inviter_id) not in invite_data:
            invite_data[str(inviter_id)] = {"joined": 0, "left": 0, "fake": 0}
        invite_data[str(inviter_id)]["left"] += 1
        save_invite_counts(guild.id, invite_data)

    save_members_data(guild.id, members_data)

# --- SLASH COMMANDS ---

# LOGS COMMANDS
@bot.tree.command(name="logs", description="Set the log channel for moderation, welcome, staff, tickets")
@app_commands.describe(
    type="The type of log to set (moderation, welcome, staff, giveaway)",
    channel="The channel where logs should be sent"
)
async def logs(interaction: discord.Interaction, type: str, channel: discord.TextChannel):
    log_types = {
        "moderation": "modlog_channel",
        "welcome": "welcome_channel",
        "staff": "stafflog_channel",
        "ticket": "giveaway_log"
    }

    type = type.lower()
    if type not in log_types:
        await interaction.response.send_message(
            "❌ Invalid type. Choose from: moderation, welcome, staff, ticket.",
            ephemeral=True
        )
        return

    file_path = f"server_data/{interaction.guild.id}_settings.json"
    if os.path.exists(file_path):
        with open(file_path, "r") as f:
            data = json.load(f)
    else:
        data = {}

    data[log_types[type]] = channel.id

    with open(file_path, "w") as f:
        json.dump(data, f, indent=4)

    await interaction.response.send_message(
        f"✅ {type.capitalize()} log channel set to {channel.mention}.",
        ephemeral=True
    )

# INVITE TRACKER COMMANDS
@bot.tree.command(name="claim_add", description="Add claims to a user")
@app_commands.describe(user="Select the user", number="Number of claims to add")
async def claim_add(interaction: discord.Interaction, user: discord.Member, number: int):
    guild_id = interaction.guild.id
    invite_data = load_invite_data(guild_id)
    invite_data[user.id] = invite_data.get(user.id, 0) + number
    save_invite_data(guild_id, invite_data)

    embed = discord.Embed(
        title="✅ Claims Added",
        description=f"{number} claimed invites added to {user.mention}.",
        color=discord.Color.green()
    )
    embed.add_field(name="Total Claims", value=str(invite_data[user.id]), inline=False)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="claim_remove", description="Remove claims from a user")
@app_commands.describe(user="Select the user", number="Number of claims to remove")
async def claim_remove(interaction: discord.Interaction, user: discord.Member, number: int):
    guild_id = interaction.guild.id
    invite_data = load_invite_data(guild_id)
    invite_data[user.id] = max(0, invite_data.get(user.id, 0) - number)
    save_invite_data(guild_id, invite_data)

    embed = discord.Embed(
        title="❌ Claims Removed",
        description=f"{number} claimed invites removed from {user.mention}.",
        color=discord.Color.red()
    )
    embed.add_field(name="Remaining claims", value=str(invite_data[user.id]), inline=False)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="claims_check", description="Check how many claimed invites a user has")
@app_commands.describe(user="Select the user")
async def claims_check(interaction: discord.Interaction, user: discord.Member):
    guild_id = interaction.guild.id
    invite_data = load_invite_data(guild_id)
    current = invite_data.get(user.id, 0)

    embed = discord.Embed(
        title="📊 Claim Check",
        description=f"{user.mention} has claimed **{current}** invites.",
        color=discord.Color.blurple()
    )
    await interaction.response.send_message(embed=embed)

# GIVEAWAY COMMANDS
@bot.tree.command(name="gcreate", description="Create a giveaway via form")
async def gcreate(interaction: discord.Interaction):
    member = interaction.user
    if not isinstance(member, discord.Member):
        return await interaction.response.send_message("❌ You must be in a server to use this command.", ephemeral=True)

    if not has_staff_or_above(member):
        return await interaction.response.send_message("❌ You do not have permission to use this command.", ephemeral=True)

    await interaction.response.send_modal(GiveawayModal(interaction))

@bot.tree.command(name="gend", description="End a giveaway early")
@app_commands.describe(message_id="The message ID of the giveaway to end")
async def gend(interaction: discord.Interaction, message_id: str):
    member = interaction.user
    if not isinstance(member, discord.Member):
        return await interaction.response.send_message("❌ You must be in a server to use this command.", ephemeral=True)

    if not has_staff_or_above(member):
        return await interaction.response.send_message("❌ You do not have permission to use this command.", ephemeral=True)

    try:
        msg_id = int(message_id)
    except ValueError:
        return await interaction.response.send_message("❌ Invalid message ID.", ephemeral=True)

    if msg_id not in giveaways:
        return await interaction.response.send_message("❌ Giveaway not found.", ephemeral=True)

    await interaction.response.send_message("✅ Ending giveaway...", ephemeral=True)
    await end_giveaway(msg_id)

@bot.tree.command(name="greroll", description="Reroll winners for a giveaway")
@app_commands.describe(message_id="The message ID of the giveaway to reroll")
async def greroll(interaction: discord.Interaction, message_id: str):
    member = interaction.user
    if not isinstance(member, discord.Member):
        return await interaction.response.send_message("❌ You must be in a server to use this command.", ephemeral=True)

    if not has_staff_or_above(member):
        return await interaction.response.send_message("❌ You do not have permission to use this command.", ephemeral=True)

    try:
        msg_id = int(message_id)
    except ValueError:
        return await interaction.response.send_message("❌ Invalid message ID.", ephemeral=True)

    # Check if giveaway exists in stored data
    guild_path = f"giveaway/{interaction.guild.id}.json"
    if not os.path.exists(guild_path):
        return await interaction.response.send_message("❌ No giveaway data found.", ephemeral=True)

    with open(guild_path, "r") as f:
        data = json.load(f)

    giveaway_data = data.get(str(msg_id))
    if not giveaway_data:
        return await interaction.response.send_message("❌ Giveaway not found.", ephemeral=True)

    participants = giveaway_data.get("entries", [])
    if not participants:
        return await interaction.response.send_message("❌ No participants found in this giveaway.", ephemeral=True)

    # Reroll winners
    winners = random.sample(participants, min(len(participants), giveaway_data["winners"]))
    winner_mentions = []
    for uid in winners:
        user = interaction.guild.get_member(uid) or await bot.fetch_user(uid)
        if user:
            winner_mentions.append(user.mention)

    embed = discord.Embed(
        title="🎉 Giveaway Rerolled!",
        description=f"**Prize:** {giveaway_data['prize']}\n**New Winner(s):** {', '.join(winner_mentions)}",
        color=discord.Color.red()
    )

    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="glist", description="List all active giveaways")
async def glist(interaction: discord.Interaction):
    if not giveaways:
        return await interaction.response.send_message("❌ No active giveaways found.", ephemeral=True)

    guild_giveaways = [g for g in giveaways.values() if g["channel"] in [ch.id for ch in interaction.guild.channels]]
    
    if not guild_giveaways:
        return await interaction.response.send_message("❌ No active giveaways in this server.", ephemeral=True)

    embed = discord.Embed(title="🎉 Active Giveaways", color=discord.Color.red())
    
    for gid, g in giveaways.items():
        if g["channel"] in [ch.id for ch in interaction.guild.channels]:
            channel = interaction.guild.get_channel(g["channel"])
            host = interaction.guild.get_member(g["host"]) or bot.get_user(g["host"])
            embed.add_field(
                name=f"Prize: {g['prize']}",
                value=f"Channel: {channel.mention if channel else 'Unknown'}\nHost: {host.mention if host else 'Unknown'}\nEntries: {len(g['entries'])}\nEnds: <t:{int(g['end_time'].timestamp())}:R>",
                inline=False
            )

    await interaction.response.send_message(embed=embed, ephemeral=True)

# AUTO JOIN ROLE COMMANDS
@bot.tree.command(name="join_role", description="Set a role to automatically give when someone joins")
@app_commands.checks.has_permissions(manage_roles=True)
async def join_role(interaction: discord.Interaction, role: discord.Role):
    if role >= interaction.guild.me.top_role:
        await interaction.response.send_message("That role is higher than my top role. Please choose a lower role.", ephemeral=True)
        return

    save_setting(interaction.guild.id, "join_role", role.id)
    await interaction.response.send_message(f"✅ Members who join will now receive the **{role.name}** role.", ephemeral=True)

@bot.tree.command(name="invites", description="Check how many people a user has invited")
async def invites(interaction: discord.Interaction, user: discord.User = None):
    user = user or interaction.user
    invite_data = load_invite_counts(interaction.guild.id)
    joined = invite_data.get(str(user.id), {}).get("joined", 0)
    left = invite_data.get(str(user.id), {}).get("left", 0)
    fake = invite_data.get(str(user.id), {}).get("fake", 0)
    net_invites = joined - left - fake

    embed = discord.Embed(
        title=f"Invite Stats for {user.name}",
        description=(
            f"**Joined:** {joined}\n"
            f"**Left:** {left}\n"
            f"**Fake Invites (accounts < 7 days):** {fake}\n"
            f"**Net Invites:** {net_invites}"
        ),
        color=discord.Color.red()
    )
    embed.set_thumbnail(url=user.avatar.url if user.avatar else user.default_avatar.url)

    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="invite_leaderboard", description="See the top inviters in the server.")
async def invite_leaderboard(interaction: discord.Interaction):
    invite_data = load_invite_counts(interaction.guild.id)
    leaderboard = []

    for user_id, stats in invite_data.items():
        joined = stats.get("joined", 0)
        left = stats.get("left", 0)
        net = joined - left
        leaderboard.append((user_id, joined, left, net))

    leaderboard.sort(key=lambda x: x[3], reverse=True)
    top_entries = leaderboard[:10]

    description = ""
    for i, (user_id, joined, left, net) in enumerate(top_entries, start=1):
        user = interaction.guild.get_member(int(user_id))
        name = user.mention if user else f"<@{user_id}>"
        description += f"**{i}.** {name} → **{net}** (joined: {joined}, left: {left})\n"

    if not description:
        description = "No invite data found."

    embed = discord.Embed(
        title="🏆 Invite Leaderboard",
        description=description,
        color=discord.Color.gold()
    )
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="invitesreset", description="Reset invite counts. Leave empty to reset all, or mention a user to reset one.")
@app_commands.describe(user="(Optional) The user whose invites to reset.")
@app_commands.checks.has_permissions(manage_guild=True)
async def invitesreset(interaction: discord.Interaction, user: discord.User = None):
    guild_id = interaction.guild.id
    invite_data = load_invite_counts(guild_id)
    claims_path = f"invites_{guild_id}.json"

    if user is None:
        for uid in invite_data:
            invite_data[uid] = {"joined": 0, "left": 0, "fake": 0}
        save_invite_counts(guild_id, invite_data)

        if os.path.exists(claims_path):
            with open(claims_path, "w") as f:
                json.dump({}, f, indent=4)

        await interaction.response.send_message("✅ All invite stats and claims have been reset.", ephemeral=True)
    else:
        uid = str(user.id)
        if uid in invite_data:
            invite_data[uid] = {"joined": 0, "left": 0, "fake": 0}
            save_invite_counts(guild_id, invite_data)

        if os.path.exists(claims_path):
            try:
                with open(claims_path, "r") as f:
                    claims = json.load(f)
                if uid in claims:
                    del claims[uid]
                    with open(claims_path, "w") as f:
                        json.dump(claims, f, indent=4)
            except json.JSONDecodeError:
                pass

        await interaction.response.send_message(f"✅ Invite stats and claims reset for {user.mention}.", ephemeral=True)

# LOCK/UNLOCK COMMANDS
@bot.tree.command(name="lock", description="Lock the current channel for non-staff.")
async def lock(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    channel = interaction.channel
    guild = interaction.guild
    staff_role = await get_staff_role(guild)

    if not staff_role:
        await interaction.followup.send("❌ Couldn't find a role named **Staff Team**.")
        return

    overwrite = channel.overwrites_for(guild.default_role)
    overwrite.send_messages = False
    await channel.set_permissions(guild.default_role, overwrite=overwrite)

    await interaction.followup.send(f"🔒 Locked {channel.mention} for everyone except **{staff_role.name}**.")
    await channel.send("🔒 This channel has been locked by staff.")

@bot.tree.command(name="unlock", description="Unlock the current channel for everyone.")
async def unlock(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    channel = interaction.channel
    guild = interaction.guild

    overwrite = channel.overwrites_for(guild.default_role)
    overwrite.send_messages = None
    await channel.set_permissions(guild.default_role, overwrite=overwrite)

    await interaction.followup.send(f"🔓 Unlocked {channel.mention}.")
    await channel.send("🔓 This channel has been unlocked by staff.")

# STAFF ROLE COMMANDS
@bot.tree.command(name="staffupdate", description="Promote or demote a staff member")
@app_commands.describe(member="The staff member to update", new_role="The new role to assign (choose from hierarchy)")
async def staffupdate(interaction: discord.Interaction, member: discord.Member, new_role: str):
    await interaction.response.defer(ephemeral=True)

    hierarchy = [
        "Member", "Trainee", "Helper", "Moderator",
        "Sr Moderator", "Administrator", "Sr Administrator", "Developer", "Management", "Executive", "Co Owner", "Owner"
    ]
    role_obj = discord.utils.get(interaction.guild.roles, name=new_role)
    if not role_obj or role_obj.name not in hierarchy:
        return await interaction.followup.send(
            f"⚠️ `{new_role}` is not in the staff hierarchy.",
            ephemeral=True
        )

    gid = str(interaction.guild.id)
    path = f"staffroledata_{gid}.json"
    if os.path.exists(path):
        with open(path, "r") as f:
            data = json.load(f)
    else:
        data = {}

    old_name = data.get(str(member.id), "Member")
    old_idx = hierarchy.index(old_name)
    new_idx = hierarchy.index(new_role)

    invoker_id = str(interaction.user.id)
    invoker_name = data.get(invoker_id, "Member")
    invoker_idx = hierarchy.index(invoker_name)

    if member.id == interaction.user.id:
        return await interaction.followup.send(
            "❌ You cannot promote or demote yourself.",
            ephemeral=True
        )

    if old_idx >= invoker_idx and interaction.user.id != interaction.guild.owner_id:
        return await interaction.followup.send(
            f"❌ You cannot modify {member.mention} because their current rank (`{old_name}`) is equal to or higher than yours (`{invoker_name}`).",
            ephemeral=True
        )

    if new_idx >= invoker_idx and interaction.user.id != interaction.guild.owner_id:
        return await interaction.followup.send(
            f"❌ You cannot assign the role `{new_role}` because it's equal to or higher than your own rank (`{invoker_name}`).",
            ephemeral=True
        )

    if old_name == new_role:
        return await interaction.followup.send(
            f"⚠️ {member.mention} already has the role `{new_role}`.",
            ephemeral=True
        )

    data[str(member.id)] = new_role
    with open(path, "w") as f:
        json.dump(data, f, indent=4)

    is_promo = new_idx > old_idx
    title = (
        "<:arrowup:1398792098857357462> Staff Promotion <:arrowup:1398792098857357462>"
        if is_promo else
        "<:arrowdown:1398791955588186152> Staff Demotion <:arrowdown:1398791955588186152>"
    )
    action = "PROMOTED to" if is_promo else "DEMOTED to"
    by = "Promoted By" if is_promo else "Demoted By"

    embed = discord.Embed(
        title=title,
        description=(
            f"{member.mention} **Has Been {action}** {role_obj.mention}\n"
            f"-# {by}: {interaction.user.mention}"
        ),
        color=discord.Color.green() if is_promo else discord.Color.red()
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(
        text=f"Updated by {interaction.user}",
        icon_url=interaction.user.display_avatar.url
    )
    embed.timestamp = discord.utils.utcnow()

    member_role     = discord.utils.get(interaction.guild.roles, name="Member")
    staff_team_role = discord.utils.get(interaction.guild.roles, name="Staff Team")

    to_remove = [
        r for r in member.roles
        if (r.name in hierarchy and r.name != "Member" and r.name != new_role)
    ]
    if new_role == "Member" and staff_team_role in member.roles:
        to_remove.append(staff_team_role)

    to_add = []
    if member_role and member_role not in member.roles:
        to_add.append(member_role)
    if role_obj not in member.roles:
        to_add.append(role_obj)

    if to_remove:
        await member.remove_roles(*to_remove, reason="StaffUpdate cleanup")
    if to_add:
        await member.add_roles(*to_add, reason="StaffUpdate assignment")

    cfg = f"server_data/{interaction.guild.id}_settings.json"
    if os.path.exists(cfg):
        with open(cfg, "r") as f:
            settings = json.load(f)
        ch_id = settings.get("stafflog_channel")
        if ch_id:
            ch = interaction.guild.get_channel(ch_id)
            if ch:
                await ch.send(embed=embed)

    dm_embed = embed.copy()
    dm_embed.description = (
        f"You have been **{action.lower()}** to **{role_obj.name}**\n"
        f"-# {by}: {interaction.user}"
    )
    try:
        await member.send(embed=dm_embed)
    except discord.Forbidden:
        pass

    await interaction.followup.send(
        "✅ Staff update recorded and logged.",
        ephemeral=True
    )

@staffupdate.autocomplete('new_role')
async def staffupdate_autocomplete(interaction: discord.Interaction, current: str):
    hierarchy = {
        "Member", "Trainee", "Helper", "Moderator",
        "Sr Moderator", "Administrator", "Sr Administrator", "Developer", "Management", "Executive", "Co Owner", "Owner"
    }
    choices = [
        app_commands.Choice(name=r.name, value=r.name)
        for r in interaction.guild.roles
        if r.name in hierarchy and current.lower() in r.name.lower()
    ]
    return choices

# PURGE COMMANDS
@bot.tree.command(name="purge", description="Delete a number of messages from the channel.")
@app_commands.describe(amount="Number of messages to delete (max 100)")
async def purge(interaction: discord.Interaction, amount: int):
    print(f"[DEBUG] /purge command invoked with amount {amount} by {interaction.user}")

    if not interaction.user.guild_permissions.manage_messages:
        await interaction.response.send_message(":x: You don't have permission to manage messages.", ephemeral=True)
        return

    if amount < 1 or amount > 100:
        await interaction.response.send_message("⚠ You can only purge between 1 and 100 messages.", ephemeral=True)
        return

    await interaction.response.defer(thinking=True)

    cutoff = interaction.created_at - timedelta(seconds=1)

    def is_eligible(msg: discord.Message):
        return msg.created_at < cutoff

    try:
        purged = await interaction.channel.purge(limit=amount + 1, check=is_eligible)
        purged = purged[:amount]
    except Exception as e:
        print(f"[ERROR] Error while purging messages: {e}")
        await interaction.followup.send(":x: Failed to purge messages.", ephemeral=True)
        return

    if not purged:
        await interaction.followup.send(":x: No messages found to purge.", ephemeral=True)
        return

    embed = discord.Embed(
        title="🧹 Messages Purged",
        description=f"**{len(purged)}** messages were purged by {interaction.user.mention} in {interaction.channel.mention}.",
        color=discord.Color.orange(),
        timestamp=datetime.utcnow()
    )
    embed.set_footer(text=f"User ID: {interaction.user.id}")

    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)

    log_channel = get_moderation_log_channel(interaction.guild)
    if log_channel:
        try:
            await log_channel.send(embed=embed)
            print("[DEBUG] Purge log sent to moderation log channel.")
        except Exception as e:
            print(f"[ERROR] Failed to send embed to log channel: {e}")
    else:
        print("[DEBUG] No moderation log channel set.")

    await interaction.followup.send(embed=embed, ephemeral=True)

# PING ROLE COMMANDS
@bot.tree.command(name="ping", description="Ping a specific alert role")
@app_commands.describe(role="The role to ping")
async def ping(interaction: discord.Interaction, role: str):
    if role not in PINGABLE_ROLES:
        return await interaction.response.send_message(
            embed=discord.Embed(
                description="❌ Invalid role selected.",
                color=discord.Color.red()
            ),
            ephemeral=True
        )

    role_obj = discord.utils.get(interaction.guild.roles, name=role)
    if not role_obj:
        return await interaction.response.send_message(
            embed=discord.Embed(
                description=f"❌ Could not find the **{role}** role.",
                color=discord.Color.red()
            ),
            ephemeral=True
        )

    if role == "Quickdrop Ping":
        content = (
            f"{role_obj.mention} Join up quick! "
            f"{interaction.user.mention} is hosting a quickdrop! 🤑"
        )
    elif role == "Giveaway Ping":
        content = (
            f"{role_obj.mention} Make sure to join! "
            f"W {interaction.user.mention} for hosting a giveaway! 🎉"
        )
    elif role == "Server Booster":
        content = (
            f"{role_obj.mention} Special giveaway! "
            f"W {interaction.user.mention} for hosting a booster quickdrop! 🎉"
        )

    await interaction.response.send_message(
        content=content,
        allowed_mentions=discord.AllowedMentions(roles=True)
    )

@ping.autocomplete('role')
async def ping_autocomplete(interaction: discord.Interaction, current: str):
    return [
        app_commands.Choice(name=r, value=r)
        for r in PINGABLE_ROLES if r.lower().startswith(current.lower())
    ]

# MODERATION COMMANDS
@bot.tree.command(name="mute", description="Mute a specific member")
@app_commands.describe(member='Member to mute', reason='Reason for mute', proof='Proof attachment')
@app_commands.choices(reason=MUTE_REASONS)
async def mute(interaction: discord.Interaction, member: discord.Member, reason: app_commands.Choice[str], proof: discord.Attachment):
    duration = MUTE_DURATIONS.get(reason.value)
    if not duration:
        await interaction.response.send_message("No duration configured for this reason.", ephemeral=True)
        return

    if member.top_role > interaction.user.top_role:
        await interaction.response.send_message(
            "You can't moderate members with higher roles than yours.", ephemeral=True
        )
        return

    if member.top_role >= interaction.guild.me.top_role:
        await interaction.response.send_message(
            "I can't mute this member because their top role is higher or equal to mine.", ephemeral=True
        )
        return

    try:
        await member.edit(timed_out_until=discord.utils.utcnow() + duration, reason=reason.name)
    except Exception as e:
        await interaction.response.send_message(f"Failed to mute member: {e}", ephemeral=True)
        return

    await send_moderation_log(interaction, "🔇 Member Timed Out", member, reason.name, proof)
    await interaction.response.send_message(f"✅ {member.mention} has been muted for {str(duration)} due to **{reason.name}**.", ephemeral=True)

@bot.tree.command(name="ban", description="Ban a specific user")
@app_commands.describe(user='User to ban', reason='Reason for ban', proof='Proof attachment')
@app_commands.choices(reason=BAN_REASONS)
async def ban(interaction: discord.Interaction, user: discord.User, reason: app_commands.Choice[str], proof: discord.Attachment):
    member = interaction.guild.get_member(user.id)
    if member:
        if member.top_role > interaction.user.top_role:
            await interaction.response.send_message(
                "You can't ban members with higher roles than yours.", ephemeral=True
            )
            return

        if member.top_role >= interaction.guild.me.top_role:
            await interaction.response.send_message(
                "I can't ban this member because their top role is higher or equal to mine.", ephemeral=True
            )
            return

    try:
        await interaction.guild.ban(user, reason=reason.name)
    except Exception as e:
        await interaction.response.send_message(f"Failed to ban user: {e}", ephemeral=True)
        return

    await send_moderation_log(interaction, "🔨 Member Banned", user, reason.name, proof)
    await interaction.response.send_message(f"✅ {user.mention} has been banned for **{reason.name}**.", ephemeral=True)

@bot.tree.command(name="unmute", description="Unmute a member currently muted")
@app_commands.describe(member="Member to unmute", reason="Reason for unmute")
async def unmute(interaction: discord.Interaction, member: discord.Member, reason: str):
    if not member.timed_out_until or member.timed_out_until < discord.utils.utcnow():
        await interaction.response.send_message("This member is not currently muted.", ephemeral=True)
        return

    if member.top_role > interaction.user.top_role:
        await interaction.response.send_message(
            "You can't unmute members with higher roles than yours.", ephemeral=True
        )
        return

    if member.top_role >= interaction.guild.me.top_role:
        await interaction.response.send_message(
            "I can't unmute this member because their top role is higher or equal to mine.", ephemeral=True
        )
        return

    try:
        await member.edit(timed_out_until=None, reason=reason)
    except Exception as e:
        await interaction.response.send_message(f"Failed to unmute member: {e}", ephemeral=True)
        return

    await send_moderation_log(interaction, "🔊 Member Unmuted", member, reason)
    await interaction.response.send_message(f"✅ {member.mention} has been unmuted.", ephemeral=True)

@bot.tree.command(name="unban", description="Unban a user")
@app_commands.describe(user="User to unban", reason="Reason for unban")
async def unban(interaction: discord.Interaction, user: discord.User, reason: str):
    try:
        bans = await interaction.guild.bans()
        if discord.utils.find(lambda b: b.user.id == user.id, bans):
            await interaction.guild.unban(user, reason=reason)
        else:
            await interaction.response.send_message("❌ This user is not banned.", ephemeral=True)
            return
    except Exception as e:
        await interaction.response.send_message(f"Failed to unban user: {e}", ephemeral=True)
        return

    await send_moderation_log(interaction, "♻️ Member Unbanned", user, reason)
    await interaction.response.send_message(f"✅ {user.mention} has been unbanned.", ephemeral=True)

# MEMBER COUNT COMMAND
@bot.tree.command(name="membercount", description="Shows the number of members in the server.")
async def membercount(interaction: discord.Interaction):
    guild = interaction.guild
    total_members = guild.member_count
    humans = len([m for m in guild.members if not m.bot])
    bots = total_members - humans

    embed = discord.Embed(title="📊 Member Count", color=discord.Color.blue())
    embed.add_field(name="Total Members", value=str(total_members), inline=False)
    embed.add_field(name="Humans", value=str(humans), inline=True)
    embed.add_field(name="Bots", value=str(bots), inline=True)
    embed.set_thumbnail(url=guild.icon.url if guild.icon else discord.Embed.Empty)
    embed.set_footer(text=f"Server: {guild.name}", icon_url=guild.icon.url if guild.icon else discord.Embed.Empty)

    await interaction.response.send_message(embed=embed)

# SYNCINVITES COMMAND (Keep the original one)
@bot.tree.command(name="syncinvites", description="Sync historical invite data (Admin only)")
async def syncinvites(interaction: discord.Interaction):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("You don't have permission to use this command.", ephemeral=True)
        return

    await interaction.response.defer()

    try:
        # Get all current invites
        invites = await interaction.guild.invites()
        invite_data = {}

        for invite in invites:
            if invite.inviter:
                invite_data[invite.code] = {
                    'inviter_id': invite.inviter.id,
                    'uses': invite.uses
                }

        # Sync with database
        synced_count = await db.sync_historical_invites(interaction.guild.id, invite_data)

        embed = discord.Embed(
            title=f"{EMOJIS['check']} Invites Synced",
            description=f"Successfully synced historical invite data for {synced_count} users.",
            color=COLORS['green']
        )

        await interaction.followup.send(embed=embed)

        # Update invite cache
        await cache_invites(interaction.guild)

    except Exception as e:
        print(f"Error syncing invites: {e}")
        embed = discord.Embed(
            title=f"{EMOJIS['cross']} Sync Failed",
            description="An error occurred while syncing invite data.",
            color=COLORS['red']
        )
        await interaction.followup.send(embed=embed)

# Run the bot
if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)