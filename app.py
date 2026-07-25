import streamlit as st
import requests
from datetime import datetime, timezone
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, HRFlowable
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
import io
import matplotlib.pyplot as plt

# Page Configuration
st.set_page_config(page_title="Tokenomics Auditor Pro", page_icon="🪙", layout="wide")

# ==========================================
# 0. SAAS SESSION & AUTHENTICATION STATE
# ==========================================

# Stripe Payment Link (Replace with your actual Stripe Checkout URL)
LEMONSQUEEZY_CHECKOUT_URL = "https://tokenomics-auditor.lemonsqueezy.com/checkout/buy/8b30dafe-6b5d-40da-9acc-c9072eb36fff"
# Check URL parameters for successful payment redirect
query_params = st.query_params
if query_params.get("paid") == "true":
    st.session_state["is_pro"] = True

if "is_pro" not in st.session_state:
    st.session_state["is_pro"] = False

if "daily_searches" not in st.session_state:
    st.session_state["daily_searches"] = 0

FREE_SEARCH_LIMIT = 3

# ==========================================
# 1. HELPER & ENGINE FUNCTIONS
# ==========================================

def format_currency(num):
    """Format large numbers into standard financial notation ($B, $M, $K)."""
    if not num or num == 0:
        return "$0"
    if num >= 1_000_000_000:
        return f"${num / 1_000_000_000:,.2f}B"
    if num >= 1_000_000:
        return f"${num / 1_000_000:,.2f}M"
    if num >= 1_000:
        return f"${num / 1_000:,.2f}K"
    return f"${num:,.2f}"

@st.cache_data(ttl=300)
def fetch_tokenomics(coin_id):
    """Fetch expanded market, price, and supply metrics from CoinGecko."""
    url = f"https://api.coingecko.com/api/v3/coins/{coin_id}"
    params = {
        'localization': 'false', 
        'tickers': 'false', 
        'community_data': 'false', 
        'developer_data': 'false'
    }
    try:
        res = requests.get(url, params=params, timeout=10)
        if res.status_code == 429:
            st.error("⚠️ Rate limit reached on public CoinGecko API. Please wait a moment and click Run Audit again.")
            return None
        if res.status_code != 200:
            return None
            
        data = res.json()
        m_data = data.get('market_data', {})
        
        circ = m_data.get('circulating_supply', 0) or 0
        total = m_data.get('total_supply', 0) or m_data.get('max_supply', 0) or circ
        
        return {
            "id": coin_id,
            "name": data.get('name', 'Unknown'),
            "symbol": data.get('symbol', '').upper(),
            "price": m_data.get('current_price', {}).get('usd', 0),
            "price_change_24h": m_data.get('price_change_percentage_24h', 0),
            "mcap": m_data.get('market_cap', {}).get('usd', 0),
            "fdv": m_data.get('fully_diluted_valuation', {}).get('usd', 0),
            "volume_24h": m_data.get('total_volume', {}).get('usd', 0),
            "ath": m_data.get('ath', {}).get('usd', 0),
            "ath_change": m_data.get('ath_change_percentage', {}).get('usd', 0),
            "circ_supply": circ,
            "total_supply": total,
            "unlocked_pct": round((circ / total * 100), 2) if total > 0 else 100.0
        }
    except Exception:
        return None

@st.cache_data(ttl=300)
def fetch_tvl(coin_id):
    """Fetch protocol or chain TVL from DeFiLlama."""
    target = coin_id.strip().lower()
    for slug in [target, f"{target}-network", f"{target}-protocol"]:
        try:
            res = requests.get(f"https://api.llama.fi/protocol/{slug}", timeout=5)
            if res.status_code == 200:
                data = res.json()
                tvl_data = data.get('tvl', [])
                if tvl_data and len(tvl_data) > 0:
                    val = tvl_data[-1].get('totalLiquidityUSD', 0)
                    if val > 0:
                        return val
        except Exception:
            pass

    try:
        chain_res = requests.get("https://api.llama.fi/v2/chains", timeout=5)
        if chain_res.status_code == 200:
            chains = chain_res.json()
            for chain in chains:
                gecko_id = str(chain.get('gecko_id') or '').lower()
                name = str(chain.get('name') or '').lower()
                token_symbol = str(chain.get('tokenSymbol') or '').lower()
                if target in [gecko_id, name, token_symbol]:
                    return chain.get('tvl', 0)
    except Exception:
        pass
    return 0

def generate_supply_chart(circ_supply, total_supply):
    """Generate a clean vector donut chart for supply distribution."""
    unlocked = circ_supply
    locked = max(0, total_supply - circ_supply)
    
    labels = ['Circulating', 'Locked / Unissued']
    sizes = [unlocked, locked]
    colors_list = ['#2563EB', '#E2E8F0']
    
    fig, ax = plt.subplots(figsize=(3.2, 2.2), dpi=300)
    wedges, texts, autotexts = ax.pie(
        sizes, 
        labels=labels, 
        colors=colors_list, 
        autopct='%1.1f%%',
        startangle=140,
        pctdistance=0.75,
        textprops=dict(color="#1E293B", fontsize=8)
    )
    
    for autotext in autotexts:
        autotext.set_color('#0F172A')
        autotext.set_weight('bold')
        
    centre_circle = plt.Circle((0, 0), 0.55, fc='white')
    fig.gca().add_artist(centre_circle)
    
    ax.axis('equal')  
    plt.tight_layout()
    
    img_buf = io.BytesIO()
    plt.savefig(img_buf, format='png', bbox_inches='tight', transparent=True)
    plt.close(fig)
    img_buf.seek(0)
    return img_buf

def run_audit(coin_id):
    """Run audit checks and calculate ratios."""
    raw = fetch_tokenomics(coin_id)
    if not raw:
        return None
    tvl = fetch_tvl(coin_id)
    circ_supply = raw['circ_supply']
    total_supply = raw['total_supply']
    
    float_ratio = (circ_supply / total_supply * 100) if total_supply and total_supply > 0 else 0
    fdv = raw['fdv'] or raw['mcap']
    fdv_tvl_ratio = (fdv / tvl) if tvl > 0 else None
    
    flags = []
    if float_ratio < 25 and float_ratio > 0:
        flags.append("HIGH DILUTION RISK: Less than 25% of total tokens are circulating.")
    if raw['fdv'] > 0 and raw['mcap'] > 0 and (raw['fdv'] / raw['mcap']) > 4:
        flags.append("ELEVATED FDV MULTIPLE: Fully Diluted Valuation is over 4x Market Cap.")
    if fdv_tvl_ratio and fdv_tvl_ratio > 10:
        flags.append("HIGH VALUATION vs UTILITY: FDV to TVL ratio exceeds 10x.")
    if tvl == 0:
        flags.append("NO TVL DETECTED: Protocol has 0 tracked TVL or is non-DeFi.")

    return {
        **raw,
        "tvl": tvl,
        "float_ratio": round(float_ratio, 2),
        "fdv_tvl_ratio": round(fdv_tvl_ratio, 2) if fdv_tvl_ratio else "N/A",
        "risk_flags": flags if flags else ["No immediate automated red flags detected."]
    }

def build_pdf_bytes(audit_data):
    """Generate an executive-grade institutional PDF audit report."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36
    )
    styles = getSampleStyleSheet()
    story = []

    # Typography Styles
    title_style = ParagraphStyle(
        'DocTitle', parent=styles['Heading1'], fontSize=20, leading=24, textColor=colors.HexColor('#0F172A'), fontName='Helvetica-Bold'
    )
    sub_style = ParagraphStyle(
        'SubTitle', parent=styles['Normal'], fontSize=8.5, leading=11, textColor=colors.HexColor('#64748B')
    )
    h2_style = ParagraphStyle(
        'H2', parent=styles['Heading2'], fontSize=12, leading=15, textColor=colors.HexColor('#0F172A'), fontName='Helvetica-Bold', spaceBefore=10, spaceAfter=6
    )
    cell_header = ParagraphStyle(
        'CellHeader', parent=styles['Normal'], fontSize=8.5, leading=10, textColor=colors.HexColor('#475569'), fontName='Helvetica-Bold'
    )
    cell_value = ParagraphStyle(
        'CellValue', parent=styles['Normal'], fontSize=9, leading=12, textColor=colors.HexColor('#0F172A'), fontName='Helvetica'
    )
    flag_danger = ParagraphStyle(
        'FlagDanger', parent=styles['Normal'], fontSize=8.5, leading=12, textColor=colors.HexColor('#991B1B'), fontName='Helvetica-Bold'
    )
    flag_success = ParagraphStyle(
        'FlagSuccess', parent=styles['Normal'], fontSize=8.5, leading=12, textColor=colors.HexColor('#166534'), fontName='Helvetica'
    )

    # Document Header
    story.append(Paragraph(f"INSTITUTIONAL AUDIT: <b>{audit_data['name'].upper()} ({audit_data['symbol']})</b>", title_style))
    story.append(Spacer(1, 3))
    story.append(Paragraph(f"Generated: {datetime.now(timezone.utc).strftime('%b %d, %Y | %H:%M UTC')} &nbsp;|&nbsp; Engine: Tokenomics Auditor v2.0 Enterprise", sub_style))
    story.append(Spacer(1, 8))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#2563EB'), spaceAfter=10))

    # Market Overview Section
    story.append(Paragraph("Market & Valuation Overview", h2_style))
    
    table_data = [
        [
            Paragraph("Metric", cell_header), Paragraph("Value", cell_header),
            Paragraph("Metric", cell_header), Paragraph("Value", cell_header)
        ],
        [
            Paragraph("Current Price", cell_value),
            Paragraph(f"${audit_data['price']:,.4f} ({audit_data.get('price_change_24h', 0):+.2f}%)", cell_value),
            Paragraph("Circulating Supply", cell_value),
            Paragraph(f"{audit_data['circ_supply']:,.0f}", cell_value)
        ],
        [
            Paragraph("Market Cap", cell_value),
            Paragraph(format_currency(audit_data['mcap']), cell_value),
            Paragraph("Total / Max Supply", cell_value),
            Paragraph(f"{audit_data['total_supply']:,.0f}", cell_value)
        ],
        [
            Paragraph("FDV", cell_value),
            Paragraph(format_currency(audit_data['fdv']), cell_value),
            Paragraph("Supply Float Ratio", cell_value),
            Paragraph(f"{audit_data['float_ratio']}%", cell_value)
        ],
        [
            Paragraph("24h Trading Volume", cell_value),
            Paragraph(format_currency(audit_data.get('volume_24h', 0)), cell_value),
            Paragraph("TVL (DeFiLlama)", cell_value),
            Paragraph(format_currency(audit_data['tvl']), cell_value)
        ],
        [
            Paragraph("All-Time High (ATH)", cell_value),
            Paragraph(f"${audit_data.get('ath', 0):,.2f} ({audit_data.get('ath_change', 0):+.1f}%)", cell_value),
            Paragraph("FDV / TVL Ratio", cell_value),
            Paragraph(f"{audit_data['fdv_tvl_ratio']}", cell_value)
        ]
    ]

    t = Table(table_data, colWidths=[135, 135, 135, 135])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F8FAFC')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('PADDING', (0, 0), (-1, -1), 5),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(t)
    story.append(Spacer(1, 10))

    # Supply Breakdown & Donut Chart
    story.append(Paragraph("Supply Distribution & Liquidity Analysis", h2_style))
    
    chart_buf = generate_supply_chart(audit_data['circ_supply'], audit_data['total_supply'])
    chart_img = Image(chart_buf, width=220, height=140)
    
    summary_text = (
        f"<b>Circulating Unlocked:</b> {audit_data['float_ratio']}%<br/><br/>"
        f"<b>Supply Dynamics:</b> {audit_data['name']} has approximately "
        f"<b>{100 - float(audit_data['float_ratio']):.1f}%</b> of its max supply unissued or locked. "
        f"Unlocks can create supply overhang and sell pressure on market pairs if demand does not scale proportionately."
    )
    
    summary_p = Paragraph(summary_text, cell_value)
    
    side_table = Table([[summary_p, chart_img]], colWidths=[300, 240])
    side_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('PADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(side_table)
    story.append(Spacer(1, 10))

    # Automated Risk Evaluation Section
    story.append(Paragraph("Automated Risk Evaluation & Health Flags", h2_style))
    for flag in audit_data['risk_flags']:
        is_risk = "HIGH" in flag or "ELEVATED" in flag or "NO TVL" in flag
        icon = "⚠️ " if is_risk else "✅ "
        style = flag_danger if is_risk else flag_success
        
        flag_table = Table([[Paragraph(f"{icon}{flag}", style)]], colWidths=[540])
        flag_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#FEF2F2') if is_risk else colors.HexColor('#F0FDF4')),
            ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#FCA5A5') if is_risk else colors.HexColor('#86EFAC')),
            ('PADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(flag_table)
        story.append(Spacer(1, 4))

    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()

# ==========================================
# 2. SIDEBAR & SUBSCRIPTION CONTROLS
# ==========================================

with st.sidebar:
    st.title("💳 Plan & Subscription")
    
    if st.session_state.get("is_pro", False):
        st.success("⚡ Pro Tier Active")
    else:
        st.info("🔒 Free Tier Active")
        st.write(f"Remaining Free Queries: **{FREE_SEARCH_LIMIT - st.session_state['daily_searches']}/{FREE_SEARCH_LIMIT}**")
        
        st.divider()
        st.subheader("Upgrade to Pro ($29/mo)")
        
        # Lemon Squeezy Checkout Link
        st.markdown(f"[👉 **Subscribe to Pro ($29/mo)**]({LEMONSQUEEZY_CHECKOUT_URL})")
        
        st.divider()
        
        # Admin / Passcode Fallback
        passcode = st.text_input("Enter Pro Passcode:", type="password")
        if passcode == "PRO2026":
            st.session_state["is_pro"] = True
            st.rerun()

# ==========================================
# 3. MAIN UI INTERFACE
# ==========================================

st.title("🪙 Instant Tokenomics & Risk Auditor")
st.write("Real-time tokenomics auditing and risk analysis platform.")

col1, col2 = st.columns([3, 1])
with col1:
    token_input = st.text_input("Enter CoinGecko Coin ID (e.g., 'arbitrum', 'uniswap', 'sui'):", value="sui")
with col2:
    st.write("##")
    analyze_btn = st.button("Run Audit", type="primary")

if token_input:
    # Check limit for Free users
    if not st.session_state["is_pro"] and st.session_state["daily_searches"] >= FREE_SEARCH_LIMIT:
        st.error("⚠️ Free search limit reached for this session.")
        st.info("Upgrade to **Pro Tier** to unlock unlimited queries and executive PDF exports.")
    else:
        if analyze_btn or st.session_state["daily_searches"] == 0:
            st.session_state["daily_searches"] += 1

        with st.spinner(f"Analyzing {token_input}..."):
            audit = run_audit(token_input.strip().lower())
        
        if audit:
            st.subheader(f"{audit['name']} ({audit['symbol']}) Breakdown")
            
            # --- PUBLIC METRICS ---
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Current Price", f"${audit['price']:,.4f}")
            m2.metric("Market Cap", format_currency(audit['mcap']))
            
            # --- PRO GATED METRICS ---
            if st.session_state["is_pro"]:
                m3.metric("FDV", format_currency(audit['fdv']))
                m4.metric("TVL", format_currency(audit['tvl']))
            else:
                m3.metric("FDV", "🔒 Pro Feature")
                m4.metric("TVL", "🔒 Pro Feature")

            st.markdown("---")
            
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("### Key Ratios")
                st.write(f"**Supply Float Ratio:** `{audit['float_ratio']}%` circulating")
                if st.session_state["is_pro"]:
                    st.write(f"**FDV / TVL Ratio:** `{audit['fdv_tvl_ratio']}`")
                else:
                    st.write("**FDV / TVL Ratio:** `🔒 Pro Only`")
            
            with c2:
                st.markdown("### Automated Health Flags")
                if st.session_state["is_pro"]:
                    for flag in audit['risk_flags']:
                        if "HIGH" in flag or "ELEVATED" in flag:
                            st.warning(flag)
                        else:
                            st.success(flag)
                else:
                    st.info("🔒 Automated Risk Evaluation & Red Flags are locked for Pro Subscribers.")

            st.markdown("---")

            # --- PRO GATED PDF DOWNLOAD ---
            if st.session_state["is_pro"]:
                pdf_data = build_pdf_bytes(audit)
                st.download_button(
                    label="📄 Download PDF Executive Report",
                    data=pdf_data,
                    file_name=f"{audit['symbol']}_Tokenomics_Audit.pdf",
                    mime="application/pdf"
                )
            else:
                st.warning("📄 PDF Executive Reports are available exclusively to Pro Subscribers.")
                st.markdown(f"[🔒 **Click here to Upgrade to Pro ($29/mo)**]({STRIPE_CHECKOUT_URL})")
        else:
            st.error("Could not fetch token data. Please verify the CoinGecko ID.")