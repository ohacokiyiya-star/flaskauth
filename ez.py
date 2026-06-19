from flask import Flask, request, jsonify
from flask_cors import CORS
import json
import os
import datetime
import random
import string
import threading
import discord
from discord.ext import commands, tasks
from discord import app_commands

# ============================================
# KONFİG
# ============================================
TOKEN = os.environ.get("DISCORD_TOKEN")
GUILD_ID = 1516477840369914046
ADMIN_ID = 1461859160881893406
DATA_FILE = "keys.json"

# ============================================
# VERİTABANI
# ============================================
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r") as f:
            return json.load(f)
    return {
        "keys": {},
        "bakim_modu": False,
        "bakim_mesaji": "🔧 Bot şu anda bakımda. Lütfen daha sonra tekrar deneyin."
    }

def save_data(data):
    with open(DATA_FILE, "w") as f:
        json.dump(data, f, indent=4)

def generate_key(length=16):
    chars = string.ascii_uppercase + string.digits
    return ''.join(random.choice(chars) for _ in range(length))

# ============================================
# FLASK API
# ============================================
app = Flask(__name__)
CORS(app)

@app.route("/verify")
def verify():
    key = request.args.get("key")
    hwid = request.args.get("hwid")
    
    if not key or not hwid:
        return jsonify({"success": False, "error": "Eksik parametre"})
    
    data = load_data()
    
    # Bakim kontrolü
    if data.get("bakim_modu", False):
        return jsonify({
            "success": False, 
            "error": "bakim",
            "message": data.get("bakim_mesaji", "Bakım modu aktif")
        })
    
    if key not in data["keys"]:
        return jsonify({"success": False, "error": "Key bulunamadı"})
    
    key_info = data["keys"][key]
    
    # Dondurulmuş mu?
    if key_info["is_frozen"]:
        return jsonify({"success": False, "error": "Key donduruldu"})
    
    # Süre dolmuş mu?
    expires_at = datetime.datetime.fromisoformat(key_info["expires_at"])
    if datetime.datetime.now() > expires_at:
        return jsonify({"success": False, "error": "Key süresi doldu"})
    
    # HWID kontrolü
    if key_info["hwid"] and key_info["hwid"] != hwid:
        return jsonify({"success": False, "error": "Bu cihazda kullanılamaz (HWID eşleşmiyor)"})
    
    # İlk kullanımda HWID kilitle
    if not key_info["hwid"]:
        key_info["hwid"] = hwid
        key_info["hwid_locked"] = True
        save_data(data)
    
    return jsonify({
        "success": True, 
        "expires_at": key_info["expires_at"],
        "expires_in_hours": key_info["expires_in_hours"]
    })

@app.route("/use")
def use_key():
    key = request.args.get("key")
    hwid = request.args.get("hwid")
    
    if not key or not hwid:
        return jsonify({"success": False, "error": "Eksik parametre"})
    
    data = load_data()
    
    if key not in data["keys"]:
        return jsonify({"success": False, "error": "Key bulunamadı"})
    
    key_info = data["keys"][key]
    key_info["is_used"] = True
    key_info["used_by"] = hwid
    key_info["used_at"] = datetime.datetime.now().isoformat()
    save_data(data)
    
    return jsonify({"success": True})

@app.route("/bakim_durumu")
def bakim_durumu():
    data = load_data()
    return jsonify({
        "bakim_modu": data.get("bakim_modu", False),
        "bakim_mesaji": data.get("bakim_mesaji", "")
    })

def run_flask():
    print("[+] Flask API başlatılıyor... Port: 5000")
    app.run(host="0.0.0.0", port=5000, debug=False, use_reloader=False)

# ============================================
# DISCORD BOT
# ============================================
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="?", intents=intents, help_command=None)

# Yetki kontrolü
def yetkili_mi(interaction: discord.Interaction):
    return interaction.user.id == ADMIN_ID or interaction.user.guild_permissions.administrator

@bot.event
async def on_ready():
    print(f"[+] {bot.user} olarak giriş yapıldı!")
    print(f"[+] Sunucu ID: {GUILD_ID}")
    print(f"[+] Admin ID: {ADMIN_ID}")
    
    try:
        synced = await bot.tree.sync()
        print(f"[+] {len(synced)} komut senkronize edildi")
    except Exception as e:
        print(f"[-] Sync hatası: {e}")
    
    # Süre kontrolü görevi başlat
    check_expired_keys.start()

# ============================================
# SÜRE KONTROL (Arka plan görevi - 5 dakikada bir)
# ============================================
@tasks.loop(minutes=5)
async def check_expired_keys():
    data = load_data()
    degisti = False
    
    for key, info in list(data["keys"].items()):
        if info["is_frozen"]:
            continue
        
        expires_at = datetime.datetime.fromisoformat(info["expires_at"])
        if datetime.datetime.now() > expires_at:
            # Kullanılmışsa sadece uyar, kullanılmamışsa sil
            if not info["is_used"]:
                del data["keys"][key]
                print(f"[-] {key} süresi doldu ve silindi")
            else:
                # Kullanılmış key'in süresi doldu, pasif yap
                info["is_frozen"] = True
                print(f"[-] {key} süresi doldu, donduruldu")
            degisti = True
    
    if degisti:
        save_data(data)

# ============================================
# YARDIM KOMUTU
# ============================================
@bot.tree.command(name="help", description="Komut listesini gösterir")
async def help_command(interaction: discord.Interaction):
    embed = discord.Embed(
        title="📋 ALEV Bot Komutları",
        description="Yetkili komutları (adminler için)",
        color=discord.Color.blue()
    )
    
    embed.add_field(name="?create [key] [süre_saat] [hwid]", value="Key oluşturur", inline=False)
    embed.add_field(name="?delete [key]", value="Key siler", inline=False)
    embed.add_field(name="?freeze [key]", value="Key dondurur", inline=False)
    embed.add_field(name="?unfreeze [key]", value="Key çözer", inline=False)
    embed.add_field(name="?list", value="Tüm keyleri listeler", inline=False)
    embed.add_field(name="?hwidreset [key]", value="HWID sıfırlar", inline=False)
    embed.add_field(name="?bakim", value="Bakım modunu açar/kapatır", inline=False)
    embed.add_field(name="?durum", value="Bot durumunu gösterir", inline=False)
    
    embed.set_footer(text="ALEV Client - mertistevipx")
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ============================================
# ?create [key] [süre_saat] [hwid]
# ============================================
@bot.tree.command(name="create", description="Yeni key oluşturur")
@app_commands.describe(
    key="Key kodu (boş = otomatik)",
    sure="Süre (saat cinsinden, varsayılan 24)",
    hwid="HWID (opsiyonel, belirtilmezse ilk kullanımda kilitlenir)"
)
async def create(interaction: discord.Interaction, key: str = None, sure: int = 24, hwid: str = None):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if key is None:
        key = generate_key(12)
    
    if key in data["keys"]:
        await interaction.response.send_message(f"❌ `{key}` zaten mevcut!", ephemeral=True)
        return
    
    data["keys"][key] = {
        "created_at": datetime.datetime.now().isoformat(),
        "expires_in_hours": sure,
        "expires_at": (datetime.datetime.now() + datetime.timedelta(hours=sure)).isoformat(),
        "hwid": hwid,
        "hwid_locked": hwid is not None,
        "is_frozen": False,
        "is_used": False,
        "used_by": None,
        "used_at": None
    }
    
    save_data(data)
    
    embed = discord.Embed(
        title="✅ Key Oluşturuldu",
        color=discord.Color.green(),
        timestamp=datetime.datetime.now()
    )
    embed.add_field(name="Key", value=f"`{key}`", inline=False)
    embed.add_field(name="Süre", value=f"{sure} saat", inline=True)
    embed.add_field(name="Bitiş", value=(datetime.datetime.now() + datetime.timedelta(hours=sure)).strftime("%d.%m.%Y %H:%M"), inline=True)
    
    if hwid:
        embed.add_field(name="🔒 HWID Kilitli", value=f"`{hwid}`", inline=False)
    else:
        embed.add_field(name="🔓 HWID", value="İlk kullanımda kilitlenir", inline=False)
    
    embed.set_footer(text=f"Oluşturan: {interaction.user.name}")
    
    await interaction.response.send_message(embed=embed)

# ============================================
# ?delete [key]
# ============================================
@bot.tree.command(name="delete", description="Key siler")
@app_commands.describe(key="Silinecek key")
async def delete(interaction: discord.Interaction, key: str):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if key not in data["keys"]:
        await interaction.response.send_message(f"❌ `{key}` bulunamadı!", ephemeral=True)
        return
    
    del data["keys"][key]
    save_data(data)
    
    await interaction.response.send_message(f"✅ `{key}` silindi!", ephemeral=True)

# ============================================
# ?freeze [key]
# ============================================
@bot.tree.command(name="freeze", description="Key dondurur")
@app_commands.describe(key="Dondurulacak key")
async def freeze(interaction: discord.Interaction, key: str):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if key not in data["keys"]:
        await interaction.response.send_message(f"❌ `{key}` bulunamadı!", ephemeral=True)
        return
    
    data["keys"][key]["is_frozen"] = True
    save_data(data)
    
    await interaction.response.send_message(f"❄️ `{key}` donduruldu! Kullanıcı giriş yapamaz.", ephemeral=True)

# ============================================
# ?unfreeze [key]
# ============================================
@bot.tree.command(name="unfreeze", description="Key çözer")
@app_commands.describe(key="Çözülecek key")
async def unfreeze(interaction: discord.Interaction, key: str):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if key not in data["keys"]:
        await interaction.response.send_message(f"❌ `{key}` bulunamadı!", ephemeral=True)
        return
    
    data["keys"][key]["is_frozen"] = False
    save_data(data)
    
    await interaction.response.send_message(f"✅ `{key}` çözüldü!", ephemeral=True)

# ============================================
# ?list
# ============================================
@bot.tree.command(name="list", description="Tüm keyleri listeler")
async def list_keys(interaction: discord.Interaction):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if not data["keys"]:
        await interaction.response.send_message("📭 Hiç key bulunmuyor.", ephemeral=True)
        return
    
    # Sayfalama
    keys_list = list(data["keys"].items())
    sayfa_sayisi = (len(keys_list) // 10) + 1
    sayfa = 0
    
    embed = discord.Embed(
        title=f"📋 Key Listesi (Sayfa {sayfa+1}/{sayfa_sayisi})",
        color=discord.Color.blue(),
        timestamp=datetime.datetime.now()
    )
    
    for key, info in keys_list[sayfa*10:(sayfa+1)*10]:
        if info["is_frozen"]:
            durum = "❄️ Donduruldu"
        elif info["is_used"]:
            durum = "✅ Kullanıldı"
        else:
            durum = "🟢 Aktif"
        
        hwid_info = f"`{info['hwid']}`" if info["hwid"] else "Yok"
        kalan_sure = info["expires_in_hours"]
        
        embed.add_field(
            name=f"`{key}` - {durum}",
            value=f"⏰ {kalan_sure}s | 🔑 {hwid_info}",
            inline=False
        )
    
    embed.set_footer(text=f"Toplam: {len(data['keys'])} key")
    
    # Butonlu sayfalama
    class PaginationView(discord.ui.View):
        def __init__(self, keys_list, sayfa_sayisi):
            super().__init__(timeout=60)
            self.keys_list = keys_list
            self.sayfa_sayisi = sayfa_sayisi
            self.sayfa = 0
        
        @discord.ui.button(label="◀️", style=discord.ButtonStyle.secondary)
        async def onceki(self, interaction: discord.Interaction, button: discord.ui.Button):
            if self.sayfa > 0:
                self.sayfa -= 1
                await self.guncelle(interaction)
        
        @discord.ui.button(label="▶️", style=discord.ButtonStyle.secondary)
        async def sonraki(self, interaction: discord.Interaction, button: discord.ui.Button):
            if self.sayfa < self.sayfa_sayisi - 1:
                self.sayfa += 1
                await self.guncelle(interaction)
        
        async def guncelle(self, interaction):
            embed.clear_fields()
            embed.title = f"📋 Key Listesi (Sayfa {self.sayfa+1}/{self.sayfa_sayisi})"
            
            for key, info in self.keys_list[self.sayfa*10:(self.sayfa+1)*10]:
                if info["is_frozen"]:
                    durum = "❄️ Donduruldu"
                elif info["is_used"]:
                    durum = "✅ Kullanıldı"
                else:
                    durum = "🟢 Aktif"
                
                hwid_info = f"`{info['hwid']}`" if info["hwid"] else "Yok"
                
                embed.add_field(
                    name=f"`{key}` - {durum}",
                    value=f"⏰ {info['expires_in_hours']}s | 🔑 {hwid_info}",
                    inline=False
                )
            
            await interaction.response.edit_message(embed=embed)
    
    view = PaginationView(keys_list, sayfa_sayisi)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

# ============================================
# ?hwidreset [key]
# ============================================
@bot.tree.command(name="hwidreset", description="Key'in HWID'sini sıfırlar")
@app_commands.describe(key="HWID'si sıfırlanacak key")
async def hwidreset(interaction: discord.Interaction, key: str):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if key not in data["keys"]:
        await interaction.response.send_message(f"❌ `{key}` bulunamadı!", ephemeral=True)
        return
    
    # Eski HWID'i logla
    eski_hwid = data["keys"][key]["hwid"]
    
    data["keys"][key]["hwid"] = None
    data["keys"][key]["hwid_locked"] = False
    data["keys"][key]["is_used"] = False
    data["keys"][key]["used_by"] = None
    data["keys"][key]["used_at"] = None
    save_data(data)
    
    embed = discord.Embed(
        title="🔄 HWID Sıfırlandı",
        color=discord.Color.orange(),
        timestamp=datetime.datetime.now()
    )
    embed.add_field(name="Key", value=f"`{key}`", inline=True)
    embed.add_field(name="Eski HWID", value=f"`{eski_hwid}`" if eski_hwid else "Yok", inline=True)
    embed.add_field(name="Yeni Durum", value="İlk kullanımda tekrar kilitlenir", inline=False)
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ============================================
# ?bakim - Bakım modu
# ============================================
@bot.tree.command(name="bakim", description="Bakım modunu açar/kapatır")
@app_commands.describe(
    durum="on = açar, off = kapatır",
    mesaj="Bakım mesajı (opsiyonel)"
)
async def bakim(interaction: discord.Interaction, durum: str, mesaj: str = None):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    if durum.lower() == "on":
        data["bakim_modu"] = True
        if mesaj:
            data["bakim_mesaji"] = mesaj
        save_data(data)
        
        embed = discord.Embed(
            title="🛠️ Bakım Modu AÇILDI",
            description="Loader artık bakım mesajı gösterecek, giriş yapılamayacak.",
            color=discord.Color.red()
        )
        embed.add_field(name="Mesaj", value=data["bakim_mesaji"], inline=False)
        
        await interaction.response.send_message(embed=embed)
        
    elif durum.lower() == "off":
        data["bakim_modu"] = False
        save_data(data)
        
        embed = discord.Embed(
            title="✅ Bakım Modu KAPATILDI",
            description="Loader tekrar girişlere açık.",
            color=discord.Color.green()
        )
        
        await interaction.response.send_message(embed=embed)
    
    else:
        await interaction.response.send_message("❌ Lütfen `on` veya `off` kullanın.", ephemeral=True)

# ============================================
# ?durum - Bot durumu
# ============================================
@bot.tree.command(name="durum", description="Bot durumunu gösterir")
async def durum(interaction: discord.Interaction):
    if not yetkili_mi(interaction):
        await interaction.response.send_message("❌ Yetkiniz yok!", ephemeral=True)
        return
    
    data = load_data()
    
    toplam_key = len(data["keys"])
    aktif_key = sum(1 for k, v in data["keys"].items() if not v["is_frozen"] and not v["is_used"])
    kullanilan_key = sum(1 for k, v in data["keys"].items() if v["is_used"])
    dondurulmus_key = sum(1 for k, v in data["keys"].items() if v["is_frozen"])
    
    embed = discord.Embed(
        title="📊 ALEV Bot Durumu",
        color=discord.Color.blue(),
        timestamp=datetime.datetime.now()
    )
    
    embed.add_field(name="🤖 Bot", value=f"{bot.user.mention}", inline=True)
    embed.add_field(name="🛠️ Bakım Modu", value="🟢 Kapalı" if not data["bakim_modu"] else "🔴 Açık", inline=True)
    embed.add_field(name="", value="", inline=False)
    embed.add_field(name="🔑 Toplam Key", value=str(toplam_key), inline=True)
    embed.add_field(name="🟢 Aktif", value=str(aktif_key), inline=True)
    embed.add_field(name="✅ Kullanılan", value=str(kullanilan_key), inline=True)
    embed.add_field(name="❄️ Dondurulmuş", value=str(dondurulmus_key), inline=True)
    
    embed.set_footer(text="ALEV Client - mertistevipx")
    
    await interaction.response.send_message(embed=embed, ephemeral=True)

# ============================================
# ANA ÇALIŞTIRMA
# ============================================
if __name__ == "__main__":
    # Flask'ı ayrı bir thread'de başlat
    flask_thread = threading.Thread(target=run_flask)
    flask_thread.daemon = True
    flask_thread.start()
    
    # Discord botunu ana thread'de çalıştır
    print("[+] ALEV Bot başlatılıyor...")
    bot.run(TOKEN)