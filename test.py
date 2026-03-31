import telebot
import requests
from telebot.types import ReplyKeyboardMarkup, KeyboardButton
from datetime import datetime, timezone
import json

# --- CONFIGURATION ---
TOKEN_TELEGRAM = "8362815245:AAFqCB48wABH9XVOZiXugGRZCyy7jGX9UCk"
CLE_API_FOOT   = "e933ed6a9dd368ddb009d87f1a18e8e5"
CLE_TAVILY     = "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"

# Ligues premium — les plus intéressantes pour les paris
LIGUES_PREMIUM = {
    39:  "Premier League 🏴󠁧󠁢󠁥󠁮󠁧󠁿",
    140: "La Liga 🇪🇸",
    61:  "Ligue 1 🇫🇷",
    78:  "Bundesliga 🇩🇪",
    135: "Serie A 🇮🇹",
    2:   "Champions League ⭐",
    3:   "Europa League ⭐",
    848: "Conference League ⭐",
    94:  "Liga Portugal 🇵🇹",
    88:  "Eredivisie 🇳🇱",
}

# Matchs amicaux mondiaux (clubs + sélections)
MATCHS_AMICAUX = {
    667: "Amicaux Clubs Monde 🤝",
    666: "Amicaux Sélections Monde 🌍",
}

SAISON = 2024

bot = telebot.TeleBot(TOKEN_TELEGRAM)
headers_foot = {'x-apisports-key': CLE_API_FOOT}

# ─────────────────────────────────────────────
# 1. RECHERCHE WEB VIA TAVILY
# ─────────────────────────────────────────────
def recherche_web(query):
    try:
        res = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": CLE_TAVILY,
                "query": query,
                "search_depth": "basic",
                "max_results": 5,
                "include_answer": True
            },
            timeout=15
        ).json()
        answer   = res.get("answer", "")
        snippets = " | ".join([r.get("content", "")[:200] for r in res.get("results", [])[:3]])
        return f"{answer} {snippets}".strip()
    except Exception:
        return ""

# ─────────────────────────────────────────────
# 2. RÉCUPÈRE LES MATCHS DU JOUR (TOUTES LIGUES PREMIUM)
# ─────────────────────────────────────────────
def get_matchs_du_jour():
    today   = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    all_fix = []

    # Ligues premium classiques
    for league_id, league_name in LIGUES_PREMIUM.items():
        try:
            url = f"https://v3.football.api-sports.io/fixtures?date={today}&league={league_id}&season={SAISON}"
            res = requests.get(url, headers=headers_foot, timeout=10).json()
            for f in res.get('response', []):
                f['_league_label']    = league_name
                f['_league_priority'] = list(LIGUES_PREMIUM.keys()).index(league_id)
                f['_is_friendly']     = False
                all_fix.append(f)
        except Exception:
            continue

    # Matchs amicaux européens (clubs + sélections)
    for league_id, league_name in MATCHS_AMICAUX.items():
        try:
            url = f"https://v3.football.api-sports.io/fixtures?date={today}&league={league_id}&season={SAISON}"
            res = requests.get(url, headers=headers_foot, timeout=10).json()
            for f in res.get('response', []):
                f['_league_label']    = league_name
                f['_league_priority'] = 8
                f['_is_friendly']     = True
                all_fix.append(f)
        except Exception:
            continue

    return all_fix



# ─────────────────────────────────────────────
# 3. STATS & PRÉDICTIONS API-SPORTS
# ─────────────────────────────────────────────
def get_stats_match(fixture_id, league_id):
    standings_data = {}
    try:
        url_s = f"https://v3.football.api-sports.io/standings?league={league_id}&season={SAISON}"
        res   = requests.get(url_s, headers=headers_foot, timeout=10).json()
        if res.get('response'):
            group = res['response'][0]['league']['standings']
            liste = group[0] if group else []
            for entry in liste:
                name = entry['team']['name']
                standings_data[name] = {
                    'rank':          entry['rank'],
                    'points':        entry['points'],
                    'wins':          entry['all']['win'],
                    'draws':         entry['all']['draw'],
                    'losses':        entry['all']['lose'],
                    'goals_for':     entry['all']['goals']['for'],
                    'goals_against': entry['all']['goals']['against'],
                    'form':          entry.get('form', 'N/A')
                }
    except Exception:
        pass

    predictions = {}
    try:
        pred_res = requests.get(
            f"https://v3.football.api-sports.io/predictions?fixture={fixture_id}",
            headers=headers_foot, timeout=10
        ).json()
        if pred_res.get('response'):
            p = pred_res['response'][0]['predictions']
            predictions = {
                'winner':   p.get('winner', {}).get('name', '?'),
                'pct_home': p.get('percent', {}).get('home', '0%'),
                'pct_draw': p.get('percent', {}).get('draws', '0%'),
                'pct_away': p.get('percent', {}).get('away', '0%'),
                'advice':   p.get('advice', '')
            }
    except Exception:
        pass

    return {'standings': standings_data, 'predictions': predictions}

# ─────────────────────────────────────────────
# 4. CALCUL PROBABILITÉ MULTI-SOURCES
# ─────────────────────────────────────────────
def calculer_probabilite(home, away, stats, infos_web):
    s   = stats['standings']
    p   = stats['predictions']
    hs  = s.get(home, {})
    as_ = s.get(away, {})

    # Poids 1 : prédictions API-Sports (40%)
    pct_h = int((p.get('pct_home', '0%') or '0%').replace('%', '') or 0)
    pct_d = int((p.get('pct_draw', '0%') or '0%').replace('%', '') or 0)
    pct_a = int((p.get('pct_away', '0%') or '0%').replace('%', '') or 0)

    # Poids 2 : classement (30%)
    pts_h = hs.get('points', 0)
    pts_a = as_.get('points', 0)
    rank_h = hs.get('rank', 10)
    rank_a = as_.get('rank', 10)
    total_pts = (pts_h + pts_a) or 1
    rank_score_h = round((pts_h / total_pts) * 100)
    rank_score_a = 100 - rank_score_h
    rank_score_d = max(0, 30 - abs(rank_h - rank_a) * 2)

    # Poids 3 : forme récente (30%)
    def forme_score(form_str):
        if not form_str or form_str == 'N/A':
            return 50
        score = 0
        for c in form_str[-5:]:
            if c == 'W': score += 20
            elif c == 'D': score += 10
        return score

    fh = forme_score(hs.get('form', ''))
    fa = forme_score(as_.get('form', ''))
    total_forme = (fh + fa) or 1
    forme_h = round((fh / total_forme) * 100)
    forme_a = 100 - forme_h
    forme_d = max(0, 35 - abs(fh - fa))

    # Poids 4 : infos web (bonus/malus)
    bonus_h = bonus_a = 0
    infos_lower = infos_web.lower()
    for mot in ['blessé', 'suspendu', 'absent', 'forfait', 'indisponible']:
        if mot in infos_lower:
            idx = infos_lower.find(mot)
            ctx = infos_lower[max(0, idx-60):idx+60]
            if home.lower() in ctx: bonus_h -= 8
            if away.lower() in ctx: bonus_a -= 8
    for mot in ['en forme', 'victoire', 'invaincu', 'série', 'retour']:
        if mot in infos_lower:
            idx = infos_lower.find(mot)
            ctx = infos_lower[max(0, idx-60):idx+60]
            if home.lower() in ctx: bonus_h += 5
            if away.lower() in ctx: bonus_a += 5

    # Combinaison pondérée
    fh2 = round(pct_h * 0.40 + rank_score_h * 0.30 + forme_h * 0.30) + bonus_h
    fa2 = round(pct_a * 0.40 + rank_score_a * 0.30 + forme_a * 0.30) + bonus_a
    fd2 = round(pct_d * 0.40 + rank_score_d * 0.30 + forme_d * 0.30)

    total = (fh2 + fa2 + fd2) or 1
    fh2 = round((fh2 / total) * 100)
    fa2 = round((fa2 / total) * 100)
    fd2 = 100 - fh2 - fa2

    max_val = max(fh2, fd2, fa2)
    if max_val == fh2:
        issue, gagnant, pari = "Victoire domicile", home, "1"
    elif max_val == fa2:
        issue, gagnant, pari = "Victoire extérieur", away, "2"
    else:
        issue, gagnant, pari = "Match nul", "Nul", "X"

    confiance = "Élevée" if max_val >= 65 else "Moyenne" if max_val >= 50 else "Faible"

    return {
        'gagnant': gagnant, 'issue': issue,
        'proba_h': fh2, 'proba_d': fd2, 'proba_a': fa2,
        'probabilite': max_val, 'confiance': confiance, 'conseil_pari': pari
    }

# ─────────────────────────────────────────────
# 5. SCORE D'INTÉRÊT DU MATCH (pour sélection)
# ─────────────────────────────────────────────
def score_interet(f, analyse, league_priority):
    score = 0
    score += (10 - league_priority) * 5
    score += analyse['probabilite']
    if analyse['confiance'] == "Élevée":    score += 20
    elif analyse['confiance'] == "Moyenne": score += 10
    if analyse['conseil_pari'] == "X":      score -= 15
    # Les amicaux sont un peu moins fiables pour les paris
    if f.get('_is_friendly'):               score -= 10
    return score

# ─────────────────────────────────────────────
# 6. EMOJI
# ─────────────────────────────────────────────
def emoji_conf(confiance, proba):
    if confiance == "Élevée" or proba >= 65: return "🔥"
    if confiance == "Moyenne" or proba >= 50: return "✅"
    return "⚠️"

# ─────────────────────────────────────────────
# 7. KEYBOARDS
# ─────────────────────────────────────────────
def main_keyboard():
    markup = ReplyKeyboardMarkup(row_width=1, resize_keyboard=True)
    markup.add(KeyboardButton('🎯 MEILLEURS PARIS DU JOUR'))
    return markup

# ─────────────────────────────────────────────
# 8. HANDLERS TELEGRAM
# ─────────────────────────────────────────────
@bot.message_handler(commands=['start'])
def welcome(message):
    ligues   = "\n".join([f"• {v}" for v in LIGUES_PREMIUM.values()])
    amicaux  = "\n".join([f"• {v}" for v in MATCHS_AMICAUX.values()])
    bot.send_message(
        message.chat.id,
        f"⚽ *Bot Paris Sportifs* ⚽\n\n"
        f"Je scanne chaque jour :\n\n"
        f"*🏆 Ligues premium :*\n{ligues}\n\n"
        f"*🤝 Matchs amicaux européens :*\n{amicaux}\n\n"
        f"Je sélectionne automatiquement les matchs les plus intéressants et calcule les probabilités avec recherche web.\n\n"
        f"Appuie sur le bouton 👇",
        parse_mode='Markdown',
        reply_markup=main_keyboard()
    )

@bot.message_handler(func=lambda message: message.text == '🎯 MEILLEURS PARIS DU JOUR')
def handle_scan(message):
    status_msg = bot.send_message(
        message.chat.id,
        "🔎 Scan de toutes les ligues en cours...",
        parse_mode='Markdown'
    )

    try:
        fixtures = get_matchs_du_jour()

        # Filtre les matchs pas encore joués
        fixtures = [
            f for f in fixtures
            if f['fixture']['status']['short'] not in ['FT', 'AET', 'PEN', 'CANC', 'ABD', 'LIVE', '1H', '2H', 'HT']
        ]

        if not fixtures:
            bot.edit_message_text("❌ Aucun match à venir aujourd'hui.", message.chat.id, status_msg.message_id)
            return

        bot.edit_message_text(
            f"⚙️ *{len(fixtures)} matchs* trouvés sur toutes les ligues.\nAnalyse + recherche web en cours...",
            message.chat.id, status_msg.message_id, parse_mode='Markdown'
        )

        resultats = []

        for f in fixtures:
            home       = f['teams']['home']['name']
            away       = f['teams']['away']['name']
            heure      = f['fixture']['date'][11:16]
            fixture_id = f['fixture']['id']
            league_id  = f['league']['id']
            league_lbl = f.get('_league_label', f['league']['name'])
            priority   = f.get('_league_priority', 9)

            stats     = get_stats_match(fixture_id, league_id)
            query     = f"{home} vs {away} pronostic blessures forme {datetime.now().strftime('%B %Y')}"
            infos_web = recherche_web(query)
            analyse   = calculer_probabilite(home, away, stats, infos_web)
            interet   = score_interet(f, analyse, priority)

            analyse['infos_web'] = infos_web[:130] if infos_web else "Aucune info trouvée"

            resultats.append({
                'home': home, 'away': away,
                'heure': heure, 'league': league_lbl,
                'analyse': analyse, 'interet': interet
            })

        # Tri par score d'intérêt et on garde le TOP 8
        resultats.sort(key=lambda x: x['interet'], reverse=True)
        top_matchs = resultats[:8]

        bot.delete_message(message.chat.id, status_msg.message_id)

        date_str = datetime.now().strftime('%d/%m/%Y')
        bot.send_message(
            message.chat.id,
            f"🏆 *MEILLEURS PARIS DU JOUR — {date_str}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"_Top {len(top_matchs)} matchs sélectionnés sur {len(resultats)} analysés_",
            parse_mode='Markdown'
        )

        for i, r in enumerate(top_matchs, 1):
            a    = r['analyse']
            prob = a['probabilite']
            emj  = emoji_conf(a['confiance'], prob)

            msg = (
                f"#{i} {r['league']}\n"
                f"⏰ *{r['heure']} UTC*\n"
                f"⚽ `{r['home']}` vs `{r['away']}`\n"
                f"━━━━━━━━━━━━━━\n"
                f"🏆 *Pronostic :* {a['issue']}\n"
                f"👑 *Favori :* {a['gagnant']}\n"
                f"📈 *Probabilités :* 1={a['proba_h']}%  X={a['proba_d']}%  2={a['proba_a']}%\n"
                f"🎯 *Fiabilité :* `{prob}%` {emj} — {a['confiance']}\n"
                f"🎰 *Pari conseillé :* `{a['conseil_pari']}`\n"
                f"🌐 _{a['infos_web']}_\n"
                f"━━━━━━━━━━━━━━"
            )
            bot.send_message(message.chat.id, msg, parse_mode='Markdown')

        # Récap ticket du jour
        sure_bets = [r for r in top_matchs if r['analyse']['probabilite'] >= 65 and r['analyse']['conseil_pari'] != 'X']
        if sure_bets:
            ticket = "🎟️ *TICKET DU JOUR (paris ≥65%) :*\n"
            for r in sure_bets:
                a = r['analyse']
                ticket += f"• `{a['conseil_pari']}` — {r['home']} vs {r['away']} ({r['league']}) → {a['probabilite']}% {emoji_conf(a['confiance'], a['probabilite'])}\n"
            bot.send_message(message.chat.id, ticket, parse_mode='Markdown')

    except Exception as e:
        bot.send_message(message.chat.id, f"⚠️ Erreur : {str(e)[:200]}")

bot.infinity_polling()
