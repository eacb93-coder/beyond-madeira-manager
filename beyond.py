import streamlit as st
import pandas as pd
from datetime import datetime, time, timedelta
import os
from pyairtable import Api

# ==============================================================================
# 1. CONFIGURAÇÃO & SEGURANÇA (LEITURA DE SECRETS)
# ==============================================================================
st.set_page_config(page_title="Beyond Madeira Manager vFinal", page_icon="🚗", layout="wide")

# --- SEGURANÇA: LER DO ARQUIVO SECRETO ---
try:
    # Busca a senha dentro de .streamlit/secrets.toml
    AIRTABLE_API_KEY = st.secrets["AIRTABLE_TOKEN"]
except FileNotFoundError:
    # Se não achar o arquivo (ex: primeira vez rodando), avisa o usuário
    st.error("❌ ERRO DE CONFIGURAÇÃO: Arquivo '.streamlit/secrets.toml' não encontrado.")
    st.info("Crie uma pasta '.streamlit' e um arquivo 'secrets.toml' com seu Token.")
    st.stop()
except KeyError:
    st.error("❌ ERRO DE CONFIGURAÇÃO: Token 'AIRTABLE_TOKEN' não encontrado no arquivo secrets.")
    st.stop()

# IDs DA BASE (Esses podem ficar no código, são apenas endereços)
BASE_ID = "appKhPwEBxolWaO9r"        # Beyond Madeira Knowledge
TABLE_ID = "tblhWvIVo72kWqK0l"       # Tabela RENT CAR
FILE_NAME = "frota.csv"              # Backup Local

# ==============================================================================
# 2. MOTOR DE DADOS (MAPEAMENTO PT-BR -> EN)
# ==============================================================================
def load_data():
    """
    Lê o Airtable usando nomes reais (PT-BR) e traduz para lógica do sistema.
    """
    # TENTA CONEXÃO ONLINE
    try:
        api = Api(AIRTABLE_API_KEY)
        table = api.table(BASE_ID, TABLE_ID)
        records = table.all()
        
        rows = []
        for r in records:
            f = r['fields']
            
            # --- MAPEAMENTO: NOMES REAIS (DESCOBERTOS NA ESPIONAGEM) ---
            raw_name = f.get('Carro', 'Sem Nome')
            if raw_name == 'Sem Nome': continue 
            
            # Limpeza de preços (Remove € e converte texto para float)
            def clean_price(val):
                if isinstance(val, (int, float)): return float(val)
                if isinstance(val, str): 
                    return float(val.replace('€', '').replace(',', '.').strip())
                return 0.0

            p_low = clean_price(f.get('Preço Época Baixa', 0))
            p_high = clean_price(f.get('Preço Época Alta', 0))
            
            # Gera chave única (Ex: "Fiat Panda" -> "fiat_panda")
            generated_key = raw_name.lower().replace(" ", "_").replace("-", "")
            
            # --- REGRAS DE NEGÓCIO INJETADAS ---
            
            # 1. Isca (Space Star <= 25)
            is_bait_car = False
            if "space" in generated_key and p_low <= 25:
                is_bait_car = True
            
            # 2. Taxa Aeroporto (Panda/Space=40, Resto=15)
            fee = 15.0
            if "panda" in generated_key or "spacestar" in generated_key:
                fee = 40.0

            rows.append({
                "car_key": generated_key,
                "name": raw_name,
                "price_low": p_low,
                "price_high": p_high,
                "delivery_fee": fee,
                "is_bait": is_bait_car
            })
        
        # SUCESSO: Atualiza Backup Local
        df = pd.DataFrame(rows)
        df.to_csv(FILE_NAME, index=False)
        return df
        
    except Exception as e:
        # Se falhar (internet ou token), tenta usar o backup
        st.warning(f"⚠️ Modo Offline Ativado (Erro: {e})")
        if os.path.exists(FILE_NAME):
            return pd.read_csv(FILE_NAME)
        else:
            st.error("❌ ERRO CRÍTICO: Sem conexão e sem backup local.")
            return pd.DataFrame()

# ==============================================================================
# 3. MOTOR DE CÁLCULO (PRO-RATA & CROSS-SEASON)
# ==============================================================================

def is_high_season(check_date):
    """
    Alta: Jul, Ago, Set e 01-05 Jan.
    Baixa: Todo o resto.
    """
    m = check_date.month
    d = check_date.day
    
    if m in [7, 8, 9]: return True
    if m == 1 and d <= 5: return True
    return False

def calculate_price(car_row, start_dt, end_dt, extra_driver):
    # Duração com Tolerância de 2h
    duration = end_dt - start_dt
    days = duration.days
    hours = duration.seconds / 3600
    
    msg_alerta = ""
    if hours > 2:
        days += 1
        msg_alerta = f"⚠️ Tolerância Excedida (+{hours:.1f}h). Cobrando diária extra."
    
    days = max(1, days) 

    # Loop Dia-a-Dia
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

    # Extras e Totais
    fee = car_row['delivery_fee']
    extras = (5 * days) if extra_driver else 0
    total_final = total_rental + fee + extras

    # Texto descritivo
    desc = []
    if d_low > 0: desc.append(f"{d_low} days (Low Season)")
    if d_high > 0: desc.append(f"{d_high} days (High Season)")
    
    return {
        "days": days, "d_low": d_low, "d_high": d_high,
        "rental": total_rental, "fee": fee, "extras": extras,
        "total": total_final, "desc": " + ".join(desc), "warn": msg_alerta
    }

# ==============================================================================
# 4. GERADOR DE E-MAIL
# ==============================================================================
def generate_email(res, car_name, client_name, is_upsell, df, s_dt, e_dt):
    
    benefits = """
✅ Included in all options
Full insurance (CDW - No Excess)
Unlimited mileage
No deposit required / No credit card required
24/7 Roadside assistance
Support from our team during your stay
Free access to our offline Madeira map with local tips
All cars can be substituted for similar category models.
Let us know which one you'd prefer — we're happy to help you secure your booking!"""

    def fmt(r, p_low, p_high):
        lines = []
        if r['d_low'] > 0: lines.append(f"  • Low Season: {r['d_low']} days x €{p_low} = €{r['d_low']*p_low}")
        if r['d_high'] > 0: lines.append(f"  • High Season: {r['d_high']} days x €{p_high} = €{r['d_high']*p_high}")
        return "\n".join(lines)

    # CENÁRIO UPSELL
    if is_upsell and df is not None:
        try:
            panda = df[df['car_key'].str.contains('panda')].iloc[0]
            ibiza = df[df['car_key'].str.contains('ibiza')].iloc[0]
            c_p = calculate_price(panda, s_dt, e_dt, False)
            c_i = calculate_price(ibiza, s_dt, e_dt, False)

            return f"""Subject: Booking Request: Mitsubishi Spacestar - {client_name}

Hi {client_name}! Thank you for your booking request! 
Unfortunately, the Mitsubishi Space Star at €25/day is no longer available. However, based on your dates ({c_i['desc']}), we have calculated the best options:

🚗 {panda['name']} (Budget Option)
{fmt(c_p, panda['price_low'], panda['price_high'])}
  • Airport delivery fee: €{c_p['fee']}
  • TOTAL: €{c_p['total']}

🚗 {ibiza['name']} ⭐ RECOMMENDED
  • Turbocharged engine — much more power for Madeira's mountain roads
{fmt(c_i, ibiza['price_low'], ibiza['price_high'])}
  • Airport delivery fee: €{c_i['fee']} (You save €25 on fees!)
  • TOTAL: €{c_i['total']}

We highly recommend the Seat Ibiza for the extra power!
{benefits}"""
        except: return "Erro: Não encontrei carros para Upsell (Panda/Ibiza)."

    # CENÁRIO CONFIRMAÇÃO
    else:
        orig = df[df['name'] == car_name].iloc[0]
        return f"""Subject: Booking Confirmation: {car_name} - {client_name}

Hi {client_name}! 
We are pleased to confirm the **{car_name}** is available.
Pricing details:

🚗 **{car_name}**
  • Duration: {res['days']} Days
{fmt(res, orig['price_low'], orig['price_high'])}
  • Extras: €{res['extras']}
  • Airport delivery fee: €{res['fee']}
  • **TOTAL: €{res['total']}**

{res['warn']}
Please simply reply with "CONFIRM" if these details work for you.
{benefits}"""

# ==============================================================================
# 5. INTERFACE VISUAL
# ==============================================================================
st.title("🚗 Beyond Madeira Manager vFinal")
st.caption("Conectado ao Airtable (Aba RENT CAR) | Secure Mode")

df = load_data()

if not df.empty:
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("1. Cliente e Carro")
        c_name = st.text_input("Nome Cliente", placeholder="Ex: Grzegorz Gałan")
        car_sel = st.selectbox("Carro", df['name'].tolist())
        row = df[df['name'] == car_sel].iloc[0]
        if row['is_bait']: st.error("🎣 ISCA DETECTADA: Upsell será gerado.")
        else: st.success(f"✅ Veículo Real. Taxa: €{row['delivery_fee']}")

    with col2:
        st.subheader("2. Período")
        c1, c2 = st.columns(2)
        with c1: d_s = st.date_input("Retirada"); t_s = st.time_input("Hora Ret", value=time(10,0))
        with c2: d_e = st.date_input("Devolução"); t_e = st.time_input("Hora Dev", value=time(10,0))
        st.markdown("---")
        extra = st.checkbox("Condutor Adicional (€5/dia)")

    if st.button("CALCULAR ORÇAMENTO 🚀", type="primary"):
        if not c_name or not d_s or not d_e: st.warning("Preencha tudo.")
        else:
            dt_s = datetime.combine(d_s, t_s)
            dt_e = datetime.combine(d_e, t_e)
            res = calculate_price(row, dt_s, dt_e, extra)
            
            st.markdown("### 💰 Resultado")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Dias", res['days'])
            m2.metric("Split", f"{res['d_low']} Low / {res['d_high']} High")
            m3.metric("Taxas+", f"€{res['fee']+res['extras']}")
            m4.metric("TOTAL", f"€{res['total']}", delta_color="inverse")
            
            if res['warn']: st.error(res['warn'])
            st.markdown("---")
            email = generate_email(res, car_sel, c_name, row['is_bait'], df, dt_s, dt_e)
            st.text_area("📧 Copie o E-mail:", value=email, height=450)
else:
    st.warning("Carregando dados...")