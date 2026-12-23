import discord
from discord.ext import tasks
import os
from discord.ext import commands
import requests
from discord import app_commands
import sqlite3, time
from datetime import datetime, timedelta
TOKEN = os.getenv("TOKEN")
ID_RUOLO_SOSPESO = 1572379523691847842
REGISTRO_CHANNEL_ID = 1585036523642945718
intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)
db = sqlite3.connect("questura.db")
cur = db.cursor()
cur.execute("CREATE TABLE IF NOT EXISTS sanzioni (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, tipo TEXT, motivo TEXT, data TEXT)")
cur.execute("CREATE TABLE IF NOT EXISTS sospensioni (user_id INTEGER PRIMARY KEY, fine TEXT)")
cur.execute("CREATE TABLE IF NOT EXISTS servizio (user_id INTEGER PRIMARY KEY, inizio REAL, totale REAL DEFAULT 0)")
db.commit()
def crea_pannello():
    cur.execute("SELECT user_id, inizio FROM servizio WHERE inizio IS NOT NULL")
    righe = cur.fetchall()
    if not righe:
        testo = "Nessun agente in servizio"
    else:
        righe_testo = []
        for uid, inizio in righe:
            secondi = int(time.time() - inizio)
            ore = secondi // 3600
            minuti = (secondi % 3600) // 60
            if ore > 0:
                tempo = f"{ore}h {minuti}m"
            else:
                tempo = f"{minuti}m"
            righe_testo.append(f"🟢 <@{uid}> - {tempo} in servizio")
        testo = "\n".join(righe_testo)
    embed = discord.Embed(
        title="📋 PANNELLO SERVIZIO QUESTURA",
        description=f"**Agenti in servizio ({len(righe)}):**\n\n{testo}",
        color=0x2ecc71
    )
    return embed
class Pannello(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.button(label="🟢 ENTRATA", style=discord.ButtonStyle.green, custom_id="entrata")
    async def entrata(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur.execute("SELECT inizio FROM servizio WHERE user_id=?", (interaction.user.id,))
        r = cur.fetchone()
        if r and r[0]:
            await interaction.response.send_message("Sei già in servizio!", ephemeral=True); return
        cur.execute("INSERT INTO servizio (user_id, inizio, totale) VALUES (?,?,0) ON CONFLICT(user_id) DO UPDATE SET inizio=excluded.inizio", (interaction.user.id, time.time()))
        await interaction.response.send_message("✅ Entrato in servizio!", ephemeral=True)
        db.commit()
        await interaction.message.edit(embed=crea_pannello())
    @discord.ui.button(label="🔴 USCITA", style=discord.ButtonStyle.red, custom_id="uscita")
    async def uscita(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur.execute("SELECT inizio, totale FROM servizio WHERE user_id=?", (interaction.user.id,))
        r = cur.fetchone()
        if not r or not r[0]:
            await interaction.response.send_message("Non sei in servizio!", ephemeral=True)
            return
        minuti_sessione = int((time.time() - r[0]) / 60)
        ore_s = minuti_sessione // 60
        min_s = minuti_sessione % 60
        tot_min = int(r[1] * 60) + minuti_sessione
        ore_t = tot_min // 60
        min_t = tot_min % 60
        await interaction.response.send_message(f"Uscita! Hai fatto {ore_s} ore e {min_s} minuti. Totale: {ore_t} ore e {min_t} minuti", ephemeral=True)
        ore = minuti_sessione / 60
        cur.execute("UPDATE servizio SET inizio=NULL, totale=? WHERE user_id=?", (r[1] + ore, interaction.user.id))
        db.commit()
        await interaction.message.edit(embed=crea_pannello())
        
@bot.event
async def on_ready():
    bot.add_view(Pannello())
    await bot.tree.sync()
    print(f"Bot online come {bot.user}")
@bot.tree.command(name="pannello-servizio", description="Manda il pannello")
async def pannello(interaction: discord.Interaction):
    cur.execute("DELETE FROM servizio")
    db.commit()
    msg_inviato = await interaction.channel.send(embed=crea_pannello(), view=Pannello())
    global pannello_msg_id, canale_pannello_id
    pannello_msg_id = msg_inviato.id
    canale_pannello_id = interaction.channel.id
    if not aggiorna_pannello.is_running():
        aggiorna_pannello.start()
    await interaction.response.send_message("Pannello inviato!", ephemeral=True)
class RevocaView(discord.ui.View):
    def __init__(self, utente_id):
        super().__init__(timeout=None)
        self.utente_id = utente_id

    @discord.ui.button(label="❌ REVOCA SANZIONE", style=discord.ButtonStyle.red)
    async def revoca(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.manage_messages:
            await interaction.response.send_message("Non hai il permesso!", ephemeral=True)
            return
        membro = interaction.guild.get_member(self.utente_id)
        ruolo = interaction.guild.get_role(ID_RUOLO_SOSPESO)
        # SE E' SOSPESO -> TOGLI SOSPENSIONE
        if membro and ruolo and ruolo in membro.roles:
            await membro.remove_roles(ruolo)
            cur.execute("DELETE FROM sospensioni WHERE user_id=?", (self.utente_id,))
            for _ in range(2):
                d = datetime.now().strftime('%d/%m/%Y %H:%M')
                sql = "INSERT INTO sanzioni (user_id, tipo, motivo, data) VALUES (?,?,?,?)"
                cur.execute(sql, (self.utente_id, "Richiamo", "Ripristinato", d))
            db.commit()
            await interaction.response.send_message("✅ Sospensione revocata!", ephemeral=True)
            await interaction.message.edit(content="✅ **SOSPENSIONE REVOCATA**", view=None)
            return
        # SE E' UN RICHIAMO -> CANCELLA L'ULTIMO
        cur.execute("DELETE FROM sanzioni WHERE rowid = (SELECT MAX(rowid) FROM sanzioni WHERE user_id=?)", (self.utente_id,))
        db.commit()
        cur.execute("SELECT COUNT(*) FROM sanzioni WHERE user_id=?", (self.utente_id,))
        nuovo_totale = cur.fetchone()[0]
        await interaction.response.send_message(f"✅ Revocata! Ora ha {nuovo_totale} / 3 richiami.", ephemeral=True)
        await interaction.message.edit(content=f"✅ **REVOCATA** - Ora: {nuovo_totale} / 3", view=None)

@bot.tree.command(name="sanziona", description="Sanziona un utente con Richiamo Disciplinare o Depex Diretto")
@app_commands.describe(tipo="Scegli il tipo")
@app_commands.choices(tipo=[
    app_commands.Choice(name="Richiamo Disciplinare", value="Richiamo Disciplinare"),
    app_commands.Choice(name="Depex Diretto", value="Depex Diretto")])
async def sanziona(interaction: discord.Interaction, utente: discord.Member, tipo: str, motivo: str):
    if not interaction.user.guild_permissions.kick_members:
        await interaction.response.send_message("❌ Non hai il permesso di sanzionare.", ephemeral=True)
        return
    # PULISCI I RICHIAMI VECCHI DI PIU' DI 15 GIORNI
    cur.execute("DELETE FROM sanzioni WHERE user_id=? AND data < ?", (utente.id, (datetime.now() - timedelta(days=15)).strftime('%d/%m/%Y %H:%M')))
    db.commit()
    cur.execute("INSERT INTO sanzioni (user_id, tipo, motivo, data) VALUES (?, ?, ?, ?)", (utente.id, tipo, motivo, datetime.now().strftime('%d/%m/%Y %H:%M')))
    db.commit()
    cur.execute("SELECT COUNT(*) FROM sanzioni WHERE user_id=? AND tipo='Richiamo Disciplinare'", (utente.id,))
    totale = cur.fetchone()[0]

    db.commit()
    sospeso = False
    if totale >= 3 or tipo == "Depex Diretto":
        if tipo != "Depex Diretto":
            ruolo = discord.utils.get(interaction.guild.roles, name="Sospeso")
            if ruolo:
                try:
                    await utente.add_roles(ruolo)
                except Exception as e:
                    print(f"ERRORE RUOLO: {e}")
            sospeso = True
            # AZZERA I RICHIAMI DOPO LA SOSPENSIONE
            cur.execute("DELETE FROM sanzioni WHERE user_id=?", (utente.id,))
            db.commit()
            # SOSPENSIONE DURA 2 GIORNI
            cur.execute("INSERT OR REPLACE INTO sospensioni (user_id, fine) VALUES (?, ?)", (utente.id, (datetime.now() + timedelta(days=2)).strftime('%d/%m/%Y %H:%M')))
            db.commit()
    desc = f"👤 **Utente sanzionato:** {utente.mention}\n"
    if tipo != "Depex Diretto":
        desc += f"⚠️ **Richiami attivi:** {totale} / 3\n"
    desc += f"📝 **Motivo:** {motivo}\n"
    desc += f"👮 **Agente:** {interaction.user.mention}\n"
    if tipo == "Depex Diretto":
        titolo = "⛔ Depex Diretto"
    elif sospeso:
        titolo = "⛔ Sospensione Automatica"
    else:
        titolo = f"📋 {tipo}"
    
    e = discord.Embed(title=f"{titolo} - {utente.display_name}", description=desc, color=discord.Color.red() if tipo != "Richiamo Disciplinare" else discord.Color.orange())
    e.set_thumbnail(url=utente.display_avatar.url)
    # MANDA NEL CANALE REGISTRO CON IL BOTTONE
    await interaction.response.send_message(embed=e, view=RevocaView(utente.id))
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
# ================= ARRESTI E MULTE =================
import aiohttp

async def trova_roblox(nome):
    async with aiohttp.ClientSession() as session:
        async with session.post("https://users.roblox.com/v1/usernames/users", json={"usernames": [nome], "excludeBannedUsers": True}) as r:
            data = await r.json()
            if not data.get("data"):
                return None
            return data["data"][0]

arresti_db = {}
multe_db = {}

class ModuloArresto(discord.ui.Modal, title="🚨 NUOVO ARRESTO"):
    roblox = discord.ui.TextInput(label="Nome Roblox", placeholder="Es: Marco123")
    reati = discord.ui.TextInput(label="Reati commessi", placeholder="Es: Rapina, Fuga, Porto d'armi", style=discord.TextStyle.paragraph)
    motivo = discord.ui.TextInput(label="Dettagli / Note", placeholder="Es: Arrestato dopo inseguimento")
    durata = discord.ui.TextInput(label="Durata in minuti", placeholder="Es: 30")
    async def on_submit(self, interaction: discord.Interaction):
        utente = await trova_roblox(str(self.roblox))
        if not utente:
            await interaction.response.send_message(f"❌ Utente Roblox `{self.roblox}` non trovato!", ephemeral=True)
            return
        nome = utente["name"]; uid = utente["id"]
        if nome not in arresti_db: arresti_db[nome] = []
        arresti_db[nome].append(f"Reati: {self.reati} | {self.durata} min")
        lista_reati = "".join([f"• {r.strip()}\n" for r in str(self.reati).split(",")])
        embed = discord.Embed(title="🚨 ARRESTO EFFETTUATO", color=0xFF0000)
        embed.add_field(name="👤 Cittadino", value=f"{nome}\nID Roblox: {uid}", inline=False)
        embed.add_field(name="👮 Agente", value=interaction.user.mention, inline=False)
        embed.add_field(name="⚖️ REATI COMMESSI", value=lista_reati, inline=False)
        embed.add_field(name="📝 Dettagli", value=str(self.motivo), inline=False)
        embed.add_field(name="⏰ Durata", value=f"{self.durata} minuti", inline=False)
        r_thumb = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=420x420&format=Png&isCircular=false", timeout=10)
        thumb_url = r_thumb.json()["data"][0]["imageUrl"]
        embed.set_thumbnail(url=thumb_url)
        
        canale = bot.get_channel(REGISTRO_CHANNEL_ID)
        if canale:
            await canale.send(embed=embed)   
        await interaction.response.send_message("✅ Arresto registrato nel registro!", ephemeral=True)

class ModuloMulta(discord.ui.Modal, title="💸 NUOVA MULTA"):
    roblox = discord.ui.TextInput(label="Nome Roblox", placeholder="Es: Marco123")
    motivo = discord.ui.TextInput(label="Motivo multa", placeholder="Es: Eccesso di velocità")
    importo = discord.ui.TextInput(label="Importo", placeholder="Es: 500€")
    async def on_submit(self, interaction: discord.Interaction):
        utente = await trova_roblox(str(self.roblox))
        if not utente:
            await interaction.response.send_message(f"❌ Utente Roblox `{self.roblox}` non trovato!", ephemeral=True)
            return
        nome = utente["name"]; uid = utente["id"]
        if nome not in multe_db: multe_db[nome] = []
        multe_db[nome].append(f"{self.motivo} - {self.importo}")
        embed = discord.Embed(title="💸 MULTA EFFETTUATA", color=0xFFA500)
        embed.add_field(name="👤 Cittadino", value=f"{nome}\nID Roblox: {uid}", inline=False)
        embed.add_field(name="👮 Agente", value=interaction.user.mention, inline=False)
        embed.add_field(name="📝 Motivo", value=str(self.motivo), inline=False)
        embed.add_field(name="💰 Importo", value=str(self.importo), inline=False)
        r_thumb = requests.get(f"https://thumbnails.roblox.com/v1/users/avatar-headshot?userIds={uid}&size=420x420&format=Png&isCircular=false", timeout=10)
        thumb_url = r_thumb.json()["data"][0]["imageUrl"]
        embed.set_thumbnail(url=thumb_url)
        
        canale = bot.get_channel(REGISTRO_CHANNEL_ID)
        if canale:
            await canale.send(embed=embed)  
        await interaction.response.send_message("✅ Arresto registrato nel registro!", ephemeral=True)

class PannelloArrestiView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
    @discord.ui.button(label="🚨 ARRESTO", style=discord.ButtonStyle.red)
    async def arresto(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModuloArresto())
    @discord.ui.button(label="💸 MULTA", style=discord.ButtonStyle.green)
    async def multa(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(ModuloMulta())

@bot.tree.command(name="pannello-arresti", description="Manda il pannello arresti e multe")
async def pannello_arresti(interaction: discord.Interaction):
    embed = discord.Embed(title="🚔 PANNELLO ARRESTI E MULTE - POLIZIA DI STATO", description="Clicca un bottone per aprire la pratica.\nBasta inserire la @Roblox, il bot trova il profilo da solo.", color=0x0000FF)
    await interaction.response.send_message(embed=embed, view=PannelloArrestiView())

@bot.tree.command(name="storico", description="Vedi arresti e multe di un cittadino")
async def storico(interaction: discord.Interaction, roblox: str):
    utente = await trova_roblox(roblox)
    if not utente:
        await interaction.response.send_message(f"❌ Utente `{roblox}` non trovato!", ephemeral=True)
        return
    nome = utente["name"]
    lista_a = "\n".join(arresti_db.get(nome, ["Nessun arresto"]))
    lista_m = "\n".join(multe_db.get(nome, ["Nessuna multa"]))
    embed = discord.Embed(title=f"📋 STORICO - {nome}", color=0x0000FF)
    embed.add_field(name="🚨 Arresti", value=lista_a, inline=False)
    embed.add_field(name="💸 Multe", value=lista_m, inline=False)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="revoca-arresto", description="Togli l'ultimo arresto")
async def revoca_arresto(interaction: discord.Interaction, roblox: str):
    utente = await trova_roblox(roblox)
    if not utente or not arresti_db.get(utente["name"]):
        await interaction.response.send_message("❌ Nessun arresto da revocare", ephemeral=True)
        return
    tolto = arresti_db[utente["name"]].pop()
    await interaction.response.send_message(f"✅ Arresto revocato a {utente['name']}: {tolto}")

@bot.tree.command(name="revoca-multa", description="Togli l'ultima multa")
async def revoca_multa(interaction: discord.Interaction, roblox: str):
    utente = await trova_roblox(roblox)
    if not utente or not multe_db.get(utente["name"]):
        await interaction.response.send_message("❌ Nessuna multa da revocare", ephemeral=True)
        return
    tolto = multe_db[utente["name"]].pop()
    await interaction.response.send_message(f"✅ Multa revocata a {utente['name']}: {tolto}")


pannello_msg_id = None
canale_pannello_id = None

@tasks.loop(minutes=1)
async def aggiorna_pannello():
    if pannello_msg_id is None or canale_pannello_id is None:
        return
    try:
        canale = bot.get_channel(canale_pannello_id)
        if canale is None:
            return
        msg = await canale.fetch_message(pannello_msg_id)
        await msg.edit(embed=crea_pannello())
    except:
        pass

@aggiorna_pannello.before_loop
async def prima_di_partire():
    await bot.wait_until_ready()
@bot.tree.command(name="pulisci", description="Pulisce le sanzioni di un utente")
async def pulisci(interaction: discord.Interaction, utente: discord.Member):
    if not interaction.user.guild_permissions.manage_messages:
        await interaction.response.send_message("Non hai il permesso!", ephemeral=True)
        return
    cur.execute("DELETE FROM sanzioni WHERE user_id=?", (utente.id,))
    cur.execute("DELETE FROM sospensioni WHERE user_id=?", (utente.id,))
    db.commit()
    await interaction.response.send_message(f"Pulito {utente.mention}, ora ha 0 sanzioni!", ephemeral=True)
bot.run(TOKEN)
# fix foto
