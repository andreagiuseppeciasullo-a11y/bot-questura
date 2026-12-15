import discord
import os
from discord.ext import commands
from discord import app_commands
import sqlite3, time
from datetime import datetime
TOKEN = os.getenv("TOKEN")
ID_RUOLO_SOSPESO = 1572379523691847842
intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)
db = sqlite3.connect("questura.db")
cur = db.cursor()
cur.execute("CREATE TABLE IF NOT EXISTS sanzioni (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, tipo TEXT, motivo TEXT, data TEXT)")
cur.execute("CREATE TABLE IF NOT EXISTS servizio (user_id INTEGER PRIMARY KEY, inizio REAL, totale REAL DEFAULT 0)")
db.commit()
class Pannello(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.button(label="🟢 ENTRATA", style=discord.ButtonStyle.green, custom_id="entrata")
    async def entrata(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur.execute("SELECT inizio FROM servizio WHERE user_id=?", (interaction.user.id,))
        r = cur.fetchone()
        if r and r[0]:
            await interaction.response.send_message("Sei già in servizio!", ephemeral=True); return
        cur.execute("INSERT OR REPLACE INTO servizio (user_id, inizio) VALUES (?, ?)", (interaction.user.id, time.time())); db.commit()
        await interaction.response.send_message("✅ Entrato in servizio!", ephemeral=True)
    @discord.ui.button(label="🔴 USCITA", style=discord.ButtonStyle.red, custom_id="uscita")
    async def uscita(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur.execute("SELECT inizio, totale FROM servizio WHERE user_id=?", (interaction.user.id,))
        r = cur.fetchone()
        if not r or not r[0]:
            await interaction.response.send_message("Non sei in servizio!", ephemeral=True); return
        ore = (time.time() - r[0]) / 3600
        cur.execute("UPDATE servizio SET inizio=NULL, totale=? WHERE user_id=?", (r[1] + ore, interaction.user.id)); db.commit()
        await interaction.response.send_message(f"✅ Uscita! Hai fatto {ore:.2f} ore.", ephemeral=True)
@bot.event
async def on_ready():
    bot.add_view(Pannello())
    await bot.tree.sync()
    print(f"Bot online come {bot.user}")
@bot.tree.command(name="pannello-servizio", description="Manda il pannello")
async def pannello(interaction: discord.Interaction):
    e = discord.Embed(title="📋 PANNELLO SERVIZIO QUESTURA", description="Timbra entrata e uscita.", color=0x0000ff)
    await interaction.channel.send(embed=e, view=Pannello())
    await interaction.response.send_message("Pannello inviato!", ephemeral=True)
@bot.tree.command(name="sanzione", description="Dai una sanzione")
@app_commands.describe(utente="Chi?", tipo="Tipo", motivo="Perché?")
@app_commands.choices(tipo=[app_commands.Choice(name="Richiamo Disciplinare", value="Richiamo"), app_commands.Choice(name="Sospensione Diretta", value="Sospensione Diretta")])
async def sanzione(interaction: discord.Interaction, utente: discord.Member, tipo: str, motivo: str):
    cur.execute("INSERT INTO sanzioni (user_id, tipo, motivo, data) VALUES (?, ?, ?, ?)", (utente.id, tipo, motivo, datetime.now().strftime("%d/%m %H:%M"))); db.commit()
    cur.execute("SELECT COUNT(*) FROM sanzioni WHERE user_id=?", (utente.id,)); totale = cur.fetchone()[0]
    ruolo = interaction.guild.get_role(ID_RUOLO_SOSPESO)
    sospeso = False
    if totale >= 3 or tipo == "Sospensione Diretta":
        if ruolo:
            await utente.add_roles(ruolo); sospeso = True
    colore = 0xFF0000 if sospeso else 0xFFA500
    e = discord.Embed(title="⚠️ SANZIONE DISCIPLINARE", description=f"È stata emessa una sanzione nei confronti di {utente.mention}", color=colore)
    e.add_field(name="👤 Agente Sanzionato", value=f"{utente.mention}\n`{utente.name}`", inline=True)
    e.add_field(name="📋 Tipo", value=tipo, inline=True)
    e.add_field(name="📝 Motivo", value=motivo, inline=False)
    e.add_field(name="📊 Totale Sanzioni", value=f"{totale}/3", inline=True)
    e.add_field(name="👮‍♂️ Sanzionato da", value=interaction.user.mention, inline=True)
    if sospeso:
        e.add_field(name="🚫 STATO", value="**SOSPESO 2 GIORNI**\nRuolo Sospeso assegnato", inline=False)
    else:
        e.add_field(name="✅ STATO", value="Agente ancora in servizio", inline=False)
    e.set_thumbnail(url=utente.display_avatar.url)
    e.set_footer(text=f"Questura CARP • {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    await interaction.response.send_message(embed=e)
@bot.tree.command(name="mie-sanzioni", description="Vedi sanzioni")
async def mie(interaction: discord.Interaction, utente: discord.Member):
    cur.execute("SELECT id, tipo, motivo, data FROM sanzioni WHERE user_id=?", (utente.id,)); rows = cur.fetchall()
    if not rows: await interaction.response.send_message(f"{utente.mention} nessuna sanzione ✅"); return
    t = "\n".join([f"{r[0]}. {r[1]} - {r[2]} ({r[3]})" for r in rows])
    await interaction.response.send_message(f"📋 Sanzioni di {utente.mention}:\n{t}")
@bot.tree.command(name="revoca-sanzione", description="Revoca sanzione")
async def revoca(interaction: discord.Interaction, utente: discord.Member, numero: int):
    cur.execute("DELETE FROM sanzioni WHERE id=? AND user_id=?", (numero, utente.id)); db.commit()
    ruolo = interaction.guild.get_role(ID_RUOLO_SOSPESO)
    if ruolo and ruolo in utente.roles: await utente.remove_roles(ruolo)
    await interaction.response.send_message(f"✅ Sanzione {numero} revocata a {utente.mention}")
@bot.tree.command(name="classifica-servizio", description="Chi ha fatto più ore")
async def classifica(interaction: discord.Interaction):
    cur.execute("SELECT user_id, totale FROM servizio ORDER BY totale DESC LIMIT 10"); rows = cur.fetchall()
    testo = ""
    for i, (uid, tot) in enumerate(rows, 1):
        testo += f"{i}. <@{uid}> - {int(tot)}h {int((tot-int(tot))*60)}m\n"
    await interaction.response.send_message(f"🏆 CLASSIFICA SERVIZIO\n{testo or 'Nessuno ancora.'}")
@bot.tree.command(name="forza-uscita", description="Chiudi servizio a forza, ore non contate")
async def forza(interaction: discord.Interaction, utente: discord.Member):
    cur.execute("UPDATE servizio SET inizio=NULL WHERE user_id=?", (utente.id,)); db.commit()
    await interaction.response.send_message(f"⛔ Servizio di {utente.mention} chiuso a forza. Ore di questo turno NON contate.")
bot.run(TOKEN)