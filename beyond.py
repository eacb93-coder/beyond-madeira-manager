import streamlit as st
import pandas as pd
from datetime import datetime, time, timedelta
import os
from pyairtable import Api

# ==============================================================================
# 1. CONFIGURAÇÃO & SEGURANÇA
# ==============================================================================
st.set_page_config(page_title="Beyond Madeira Manager v3.3", page_icon="🚗", layout="wide")

try:
    AIRTABLE_API_KEY = st.secrets["AIRTABLE_TOKEN"]
except FileNotFoundError:
    st.error("❌ ERRO: Arquivo secrets.toml não encontrado.")
    st.stop()

BASE_ID = "appKhPwEBxolWaO9r"        
TABLE_ID = "tblhWvIVo72kWqK0l"       
FILE_NAME = "frota.csv"              

# --- TABELA DE PREÇOS DE LOCAIS ---
LOCATIONS = {
    "Funchal / Escritório": 0.0,
    "Aeroporto (Airport)": 20.0,
    "Caniço / Garajau": 15.0,
    "Outro Local (Sob Consulta)": 15.0
}

# ==============================================================================
# 2. MOTOR DE DADOS
# ==============================================================================
def load_data():
    try:
        api = Api(AIRTABLE_API_KEY)
        table = api.table(BASE_ID, TABLE_ID)
        records = table.all()
        
        rows = []
        for r in records:
            f = r['fields']
            raw_name = f.get('Carro', 'Sem Nome')
            if raw_name == 'Sem Nome': continue 
            
            def clean_price(val):
                if isinstance(val, (int, float)): return float(val)
                if isinstance(val, str): 
                    return float(val.replace('€', '').replace(',', '.').strip())
                return 0.0

            p_low = clean_price(f.get('Preço Época Baixa', 0))
            p_high = clean_price(f.get('Preço Época Alta', 0))
            
            generated_key = raw_name.lower().replace(" ", "_").replace("-", "")
            
            # --- REGRAS DE BASE DO CARRO ---
            base_fee = 15.0
            if "panda" in generated_key or "spacestar" in generated_key:
                base_fee = 40.0
            
            # Isca
            is_bait_car = False
            if "space" in generated_key and p_low <= 25:
                is_bait_car = True

            rows.append({
                "car_key": generated_key,
                "name": raw_name,
                "price_low": p_low,
                "price_high": p_high,
                "base_fee": base_fee,
                "is_bait": is_bait_car
            })
        
        df = pd.DataFrame(rows)
        df.to_csv(FILE_NAME, index=False)
        return df
        
    except Exception as e:
        st.warning(f"⚠️ Modo Offline (Erro: {e})")
        if os.path.exists(FILE_NAME):
            return pd.read_csv(FILE_NAME)
        else:
            return pd.DataFrame()

# ==============================================================================
# 3. MOTOR DE CÁLCULO
# ==============================================================================
def is_high_season(check_date):
    m, d = check_date.month, check_date.day
    if m in [7, 8, 9]: return True
    if m == 1 and d <= 5: return True
    if m == 12 and d >= 20: return True
    return False

def calculate_price(car_row, start_dt, end_dt, extra_driver, pick_cost, drop_cost):
    duration = end_dt - start_dt
    days = duration.days
    hours = duration.seconds / 3600
    
    msg_alerta = ""
    if hours > 2:
        days += 1
        msg_alerta = f"⚠️ Tolerância (+{hours:.1f}h). Cobrando diária extra."
    
    days = max(1, days) 

    # Loop Diárias
    total_rental = 0
    curr_date = start_dt
    d_low, d_high = 0, 0
    
    for _ in range(days):
        if is_high_season(curr_date):
            rate = car_row['price_high']
            d_high += 1
        else:
            rate = car_row['price_low']
            d_low += 1
        total_rental += rate
        curr_date += timedelta(days=1)

    # Totais
    base_fee = car_row['base_fee'] 
    location_total = pick_cost + drop_cost 
    extras = (5 * days) if extra_driver else 0
    
    total_final = total_rental + base_fee + location_total + extras

    desc = []
    if d_low > 0: desc.append(f"{d_low} days (Low Season)")
    if d_high > 0: desc.append(f"{d_high} days (High Season)")
    
    return {
        "days": days, "d_low": d_low, "d_high": d_high,
        "rental": total_rental, 
        "base_fee": base_fee,
        "loc_fee": location_total,
        "extras": extras,
        "total": total_final, "desc": " + ".join(desc), "warn": msg_alerta
    }

# ==============================================================================
# 4. GERADOR DE E-MAIL
# ==============================================================================
def generate_email(res, car_name, client_name, is_upsell, df, s_dt, e_dt, loc_p_name, loc_d_name, p_cost, d_cost):
    
    benefits = """
✅ Included in all options
Full insurance (CDW - No Excess)
Unlimited mileage
No deposit required / No credit card required
24/7 Roadside assistance
Free access to our offline Madeira map
"""

    def fmt(r, p_low, p_high):
        lines = []
        if r['d_low'] > 0: lines.append(f"  • Low Season: {r['d_low']} days x €{p_low} = €{r['d_low']*p_low}")
        if r['d_high'] > 0: lines.append(f"  • High Season: {r['d_high']} days x €{p_high} = €{r['d_high']*p_high}")
        
        fees_txt = f"  • Service Fee: €{r['base_fee']}"
        if r['loc_fee'] > 0: fees_txt += f" + Location Fees: €{r['loc_fee']}"
        lines.append(fees_txt)
        return "\n".join(lines)

    # UPSELL
    if is_upsell and df is not None:
        try:
            panda = df[df['car_key'].str.contains('panda')].iloc[0]
            ibiza = df[df['car_key'].str.contains('ibiza')].iloc[0]
            
            c_p = calculate_price(panda, s_dt, e_dt, False, p_cost, d_cost)
            c_i = calculate_price(ibiza, s_dt, e_dt, False, p_cost, d_cost)

            return f"""Subject: Booking Request: Mitsubishi Spacestar - {client_name}

Hi {client_name}! Thank you for your booking request! 
Unfortunately, the Mitsubishi Space Star at €25/day is no longer available. However, based on your dates ({c_i['desc']}), we have calculated the best options:

🚗 {panda['name']} (Budget Option)
{fmt(c_p, panda['price_low'], panda['price_high'])}
  • **TOTAL: €{c_p['total']}**

🚗 {ibiza['name']} ⭐ RECOMMENDED
  • Turbocharged engine — much more power for Madeira's mountain roads
{fmt(c_i, ibiza['price_low'], ibiza['price_high'])}
  • **TOTAL: €{c_i['total']}**

📍 Pick-up: {loc_p_name}
📍 Drop-off: {loc_d_name}

We highly recommend the Seat Ibiza for the extra power!
{benefits}"""
        except: return "Erro: Não encontrei carros para Upsell (Panda/Ibiza)."

    # CONFIRMAÇÃO
    else:
        orig = df[df['name'] == car_name].iloc[0]
        fees_text = f"  • Service/Delivery Fee: €{res['base_fee']}"
        if res['loc_fee'] > 0:
            fees_text += f"\n  • Location Fees ({loc_p_name} / {loc_d_name}): €{res['loc_fee']}"

        return f"""Subject: Booking Confirmation: {car_name} - {client_name}

Hi {client_name}! 
We are pleased to confirm the **{car_name}** is available.
Pricing details:

🚗 **{car_name}**
  • Duration: {res['days']} Days
{fmt(res, orig['price_low'], orig['price_high'])}
{fees_text}
  • Extras: €{res['extras']}
  
  **TOTAL: €{res['total']}**

📍 Pick-up: {loc_p_name}
📍 Drop-off: {loc_d_name}

{res['warn']}
Please simply reply with "CONFIRM" if these details work for you.
{benefits}"""

# ==============================================================================
# 5. INTERFACE VISUAL
# ==============================================================================
st.title("🚗 Beyond Madeira Manager v3.3")
st.caption("Correção Visual: Colunas Blindadas")

df = load_data()

if not df.empty:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("1. Cliente e Carro")
        c_name = st.text_input("Nome Cliente", placeholder="Ex: Nicholas Jackson")
        car_sel = st.selectbox("Carro", df['name'].tolist())
        row = df[df['name'] == car_sel].iloc[0]
        
        st.info(f"💰 Taxa Base deste Carro: €{row['base_fee']}")
        if row['is_bait']: st.error("🎣 ISCA DETECTADA")

    with col2:
        st.subheader("2. Detalhes da Reserva")
        c1, c2 = st.columns(2)
        with c1: 
            d_s = st.date_input("Data Retirada"); t_s = st.time_input("Hora Ret", value=time(14,30))
            loc_pick = st.selectbox("📍 Local Retirada", list(LOCATIONS.keys()), index=1) 
        with c2: 
            d_e = st.date_input("Data Devolução"); t_e = st.time_input("Hora Dev", value=time(14,0))
            loc_drop = st.selectbox("📍 Local Devolução", list(LOCATIONS.keys()), index=1)
        
        extra = st.checkbox("Condutor Adicional (€5/dia)")

    if st.button("CALCULAR ORÇAMENTO 🚀", type="primary"):
        dt_s = datetime.combine(d_s, t_s)
        dt_e = datetime.combine(d_e, t_e)
        cost_p = LOCATIONS[loc_pick]
        cost_d = LOCATIONS[loc_drop]
        
        res = calculate_price(row, dt_s, dt_e, extra, cost_p, cost_d)
        
        st.markdown("### 💰 Resultado Financeiro")
        
        # --- AQUI ESTAVA O ERRO, AGORA ESTÁ BLINDADO ---
        cols = st.columns(4)
        cols[0].metric("Aluguel (Dias)", f"€{res['rental']}")
        cols[1].metric("Taxa Base Carro", f"€{res['base_fee']}")
        cols[2].metric("Taxas Local (Airp)", f"€{res['loc_fee']}")
        cols[3].metric("TOTAL FINAL", f"€{res['total']}", delta_color="inverse")
        # -----------------------------------------------
        
        if res['warn']: st.error(res['warn'])
        st.markdown("---")
        
        email = generate_email(res, car_sel, c_name, row['is_bait'], df, dt_s, dt_e, loc_pick, loc_drop, cost_p, cost_d)
        st.text_area("📧 E-mail:", value=email, height=450)
else:
    st.warning("Carregando...")
