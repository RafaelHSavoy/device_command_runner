import streamlit as st
import os
import asyncio
import aiohttp
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from crypto import crypto_service

# Load env variables
load_dotenv()
DATABASE_URL = os.environ.get("DATABASE_URL")
SHELL_SERVICE_URL = os.environ.get(
    "SHELL_SERVICE_URL",
    "https://shell-service.provsolutions.com.br/devices/run-commands",
)

# Connect to DB and fetch devices
@st.cache_data(ttl=60)
def fetch_data():
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL not found")
    
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    # Static query: no user input is ever interpolated here. UI filters
    # (search/model) are applied in-memory on the DataFrame, never in SQL.
    query = """
    SELECT 
        d.id, d.name, d.ip, d.port, d.connection_protocol,
        m.name AS model_name,
        cc.name AS company,
        c.user AS credential_user, c.password AS credential_password,
        e.user AS enable_user, e.password AS enable_password,
        g.ip AS gateway_ip, g.port AS gateway_port,
        gc.user AS gateway_user, gc.password AS gateway_password, gc.key AS gateway_key
    FROM devices d
    LEFT JOIN models m ON d.id_model = m.id
    LEFT JOIN customer_companies cc ON d.id_customer_company = cc.id
    LEFT JOIN credentials c ON d.id_credential = c.id
    LEFT JOIN credentials e ON d.id_enable_password = e.id
    LEFT JOIN devices g ON d.id_gateway = g.id
    LEFT JOIN credentials gc ON g.id_credential = gc.id
    WHERE (d.excluded = false OR d.excluded IS NULL) AND d.name NOT LIKE '%BGP%'
    """
    with engine.connect() as conn:
        df = pd.read_sql(text(query), conn)
    engine.dispose()
    return df

# Async HTTP request to shell service
async def run_commands_on_device(session, device_payload, commands_list, sem):
    async with sem:
        payload = {
            "device": device_payload,
            "commands": commands_list
        }
        try:
            async with session.post(SHELL_SERVICE_URL, json=payload, timeout=aiohttp.ClientTimeout(total=100)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    return {"device_name": device_payload.get("_internal_name", device_payload["address"]), "success": True, "result": data}
                else:
                    try:
                        data = await resp.json()
                    except:
                        data = {"detail": {"message": await resp.text()}}
                    return {"device_name": device_payload.get("_internal_name", device_payload["address"]), "success": False, "error": data}
        except Exception as e:
            return {"device_name": device_payload.get("_internal_name", device_payload["address"]), "success": False, "error": {"detail": {"error": type(e).__name__, "message": str(e)}}}

# Decrypt password safe wrapper
def decrypt_pwd(encrypted, username):
    if not encrypted or not username:
        return ""
    try:
        return crypto_service.decrypt(encrypted, username)
    except Exception as e:
        # If decryption fails, we might want to know why, but for now return empty or mark as error
        return f"DECRYPTION_ERROR: {str(e)}"

# Main App
def main():
    st.set_page_config(page_title="Command Runner", layout="wide", page_icon="⚡")
    
    st.markdown("""
        <style>
        .main {
            background-color: #f5f7f9;
        }
        .stButton>button {
            width: 100%;
        }
        .success-card {
            padding: 1rem;
            border-radius: 0.5rem;
            background-color: #e6f4ea;
            border-left: 5px solid #34a853;
            margin-bottom: 1rem;
        }
        .error-card {
            padding: 1rem;
            border-radius: 0.5rem;
            background-color: #fce8e6;
            border-left: 5px solid #ea4335;
            margin-bottom: 1rem;
        }
        </style>
    """, unsafe_allow_html=True)

    st.title("🚀 Device Command Runner")
    st.subheader("Execute commands in parallel across multiple network devices")

    if not DATABASE_URL:
        st.error("❌ **DATABASE_URL** não encontrada. Verifique o arquivo .env ou variáveis de ambiente.")
        return

    # Fetch data
    try:
        with st.spinner("Fetching devices from database..."):
            df = fetch_data()
    except Exception as e:
        st.error(f"❌ Erro ao conectar ao banco de dados: {e}")
        return
    
    # --- Sidebar Filters ---
    st.sidebar.header("🔍 Filters & Settings")
    
    # Company Filter
    available_companies = sorted(df["company"].dropna().unique().tolist())
    selected_companies = st.sidebar.multiselect("Company", available_companies, help="Deixe vazio para todas")

    # Model Filter
    available_models = sorted(df["model_name"].dropna().unique().tolist())
    selected_models = st.sidebar.multiselect("Filter by Model", available_models, help="Deixe vazio para todos")
    
    # Name/IP Filter
    search_query = st.sidebar.text_input("Search by Name or IP")
    
    st.sidebar.divider()
    
    # Model Default Expects
    st.sidebar.subheader("🎯 Model Default Expects")
    model_expects = {}
    with st.sidebar.expander("Configure per model", expanded=False):
        for model in available_models:
            model_expects[model] = st.text_input(f"Expect for {model}", key=f"exp_{model}", placeholder="e.g. # or >")
    
    # Apply Filters
    filtered_df = df.copy()
    if selected_companies:
        filtered_df = filtered_df[filtered_df["company"].isin(selected_companies)]
    if selected_models:
        filtered_df = filtered_df[filtered_df["model_name"].isin(selected_models)]
    if search_query:
        filtered_df = filtered_df[
            filtered_df["name"].str.contains(search_query, case=False, na=False) |
            filtered_df["ip"].str.contains(search_query, case=False, na=False)
        ]
    
    # --- Main Interface ---
    
    col_stat1, col_stat2 = st.columns(2)
    col_stat1.metric("Devices Found", len(filtered_df))
    col_stat2.metric("Filtered List Size", len(filtered_df))

    with st.expander("📋 View Device List", expanded=False):
        st.dataframe(
            filtered_df[["name", "ip", "port", "connection_protocol", "model_name", "company"]],
            width="stretch", 
            hide_index=True
        )

    st.divider()

    # --- Commands Configuration ---
    st.write("### ⌨️ Commands Configuration")
    
    with st.container():
        commands_input = st.text_area(
            "Commands (one per line)", 
            placeholder="show ip int brief\nshow version ! #\nconf t ! (config)#",
            height=200,
            help="Formato: 'comando' ou 'comando ! expect'. Se omitido, usa o expect do modelo ou o global."
        )
        
        c1, c2, c3 = st.columns([2, 1, 1])
        global_expect = c1.text_input("Global Fallback Expect", value="", help="Usado se o comando e o modelo não tiverem um expect definido.")
        global_timeout = c2.number_input("Global Timeout (s)", min_value=1, max_value=3600, value=60)
        max_concurrency = c3.number_input("Max Parallelism", min_value=1, max_value=100, value=20)

    if st.button("🔥 Run Commands Now", type="primary"):
        if not commands_input.strip():
            st.warning("⚠️ Por favor, insira pelo menos um comando.")
            return
            
        if len(filtered_df) == 0:
            st.warning("⚠️ Nenhum dispositivo selecionado pelos filtros.")
            return

        # Prepare commands list
        raw_lines = [l.strip() for l in commands_input.strip().split('\n') if l.strip()]
        
        # Prepare Tasks
        payloads = []
        for _, row in filtered_df.iterrows():
            m_name = row["model_name"] if pd.notna(row["model_name"]) else "generic"
            
            # Build command list for THIS device based on its model
            device_commands = []
            for line in raw_lines:
                if "!" in line:
                    cmd_part, exp_part = line.split("!", 1)
                    cmd_text = cmd_part.strip()
                    cmd_expect = exp_part.strip()
                else:
                    cmd_text = line
                    # Fallback order: Model Expect -> Global Expect
                    cmd_expect = model_expects.get(m_name, "")
                    if not cmd_expect:
                        cmd_expect = global_expect
                
                device_commands.append({
                    "command": cmd_text,
                    "expect": cmd_expect if cmd_expect else "",
                    "timeout": global_timeout
                })

            # Device credentials
            username = row["credential_user"] if pd.notna(row["credential_user"]) else ""
            password = decrypt_pwd(row["credential_password"], username) if pd.notna(row["credential_password"]) else ""
            
            enable_username = row["enable_user"] if pd.notna(row["enable_user"]) else username
            enable_password = decrypt_pwd(row["enable_password"], enable_username) if pd.notna(row["enable_password"]) else ""

            device_payload = {
                "address": row["ip"],
                "port": int(row["port"]) if pd.notna(row["port"]) else 22,
                "user": username,
                "password": password,
                "protocol": row["connection_protocol"] if pd.notna(row["connection_protocol"]) else "ssh",
                "model": m_name,
                "_internal_name": row["name"]
            }
            if enable_password:
                device_payload["enable_password"] = enable_password
            
            # Gateway logic
            if pd.notna(row["gateway_ip"]):
                g_user = row["gateway_user"] if pd.notna(row["gateway_user"]) else ""
                g_pass = decrypt_pwd(row["gateway_key"], g_user) if pd.notna(row["gateway_key"]) else ""
                
                device_payload["gateway"] = {
                    "address": row["gateway_ip"],
                    "port": int(row["gateway_port"]) if pd.notna(row["gateway_port"]) else 22,
                    "user": g_user,
                    "key": g_pass
                }
            
            payloads.append((device_payload, device_commands))

        async def run_with_progress(items, limit, status_obj):
            sem = asyncio.Semaphore(limit)
            results = []
            async with aiohttp.ClientSession() as session:
                tasks = [run_commands_on_device(session, p[0], p[1], sem) for p in items]
                for i, task in enumerate(asyncio.as_completed(tasks)):
                    res = await task
                    results.append(res)
                    icon = "✅" if res["success"] else "❌"
                    status_obj.write(f"{icon} ({len(results)}/{len(items)}) {res['device_name']}")
            return results

        # Execution
        with st.status(f"Executing on {len(payloads)} devices...", expanded=True) as status:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            results = loop.run_until_complete(run_with_progress(payloads, max_concurrency, status))
            loop.close()
            status.update(label="✅ Execution finished!", state="complete", expanded=False)

        # --- Display Results ---
        successes = [r for r in results if r["success"]]
        failures = [r for r in results if not r["success"]]

        st.divider()
        st.write("### 📊 Execution Summary")
        
        tab_s, tab_f = st.tabs([f"✅ Success ({len(successes)})", f"❌ Failed ({len(failures)})"])
        
        with tab_s:
            if not successes:
                st.info("Nenhum dispositivo retornou sucesso.")
            else:
                for s in successes:
                    with st.expander(f"🟢 {s['device_name']}"):
                        data = s["result"]
                        if "command_responses" in data:
                            for cr in data["command_responses"]:
                                st.write(f"**Command:** `{cr.get('command')}`")
                                st.code(cr.get("result", ""), language="text")
                        if "complete_result" in data:
                            st.write("**Full Output:**")
                            st.code(data["complete_result"], language="text")

        with tab_f:
            if not failures:
                st.info("Nenhuma falha registrada.")
            else:
                for f in failures:
                    with st.expander(f"🔴 {f['device_name']}"):
                        err = f["error"]
                        if "detail" in err:
                            d = err["detail"]
                            if isinstance(d, dict):
                                st.error(f"**Error:** {d.get('error', 'Unknown')}")
                                st.warning(f"**Message:** {d.get('message', 'No message provided')}")
                            else:
                                st.json(d)
                        else:
                            st.json(err)

if __name__ == "__main__":
    main()
