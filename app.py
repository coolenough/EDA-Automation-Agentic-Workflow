from pathlib import Path
import streamlit as st

from agent.agent import app
from agent.settings import load_settings, save_settings, apply_settings

st.set_page_config(page_title="EDA Automation Dashboard", page_icon="📊", layout="wide")

st.title("EDA Automation Dashboard")
st.caption("Run the agent workflow on a CSV file and inspect the generated cleaning code, analysis code, and report.")

settings_tab, workflow_tab = st.tabs(["Settings", "Workflow"])

with settings_tab:
    st.subheader("Model & API Settings")
    settings = load_settings()
    provider = st.text_input("Provider", value=settings.get("provider", ""))
    model = st.text_input("Model", value=settings.get("model", ""))
    model_api_key = st.text_input("API Key", value=settings.get("model_api_key", ""), type="password")
    model_base_url = st.text_input("Base URL", value=settings.get("model_base_url", ""))
    heavy_model = st.text_input("Heavy Model", value=settings.get("heavy_model", ""))
    light_model = st.text_input("Light Model", value=settings.get("light_model", ""))
    python_interpreter = st.text_input("Python Interpreter", value=settings.get("python_interpreter", "python"))

    if st.button("Save settings", type="primary"):
        payload = {
            "provider": provider,
            "model": model,
            "model_api_key": model_api_key,
            "model_base_url": model_base_url,
            "heavy_model": heavy_model,
            "light_model": light_model,
            "python_interpreter": python_interpreter,
        }
        save_settings(payload)
        apply_settings(payload)
        st.success("Settings saved locally to settings.json")

with workflow_tab:
    default_csv = "test_data9.csv"
    if Path(default_csv).exists():
        default_value = default_csv
    else:
        default_value = ""

    csv_path = st.text_input("CSV path", value=default_value, help="Provide a local CSV path to analyze")
    uploaded_file = st.file_uploader("Or upload a CSV file", type=["csv"])

    if uploaded_file is not None:
        save_path = Path(uploaded_file.name)
        save_path.write_bytes(uploaded_file.getvalue())
        st.success(f"Saved uploaded file to {save_path}")
        csv_path = str(save_path)

    run_button = st.button("Run workflow", type="primary")

    if run_button:
        if not csv_path:
            st.error("Please provide a CSV path first.")
            st.stop()

        csv_file = Path(csv_path).expanduser().resolve()
        if not csv_file.exists():
            st.error(f"The file does not exist: {csv_file}")
            st.stop()

        initial_state = {
            "dataset_description": "",
            "dataset_path": str(csv_file),
            "Python_code": "",
            "code_review": "",
            "quality_check": False,
            "Code_description": "",
            "error_traceback": "",
            "execution_status": False,
            "retry_count": 0,
            "report": "",
        }

        with st.spinner("Running the EDA workflow..."):
            result = app.invoke(initial_state, config={"recursion_limit": 50})

        st.success("Workflow completed")

        tab1, tab2, tab3, tab4 = st.tabs(["Summary", "Cleaning Code", "Analysis Code", "Report"])

        with tab1:
            st.text_area("Dataset Description", result.get("dataset_description", ""), height=180)
            st.text_area("Code Review", result.get("code_review", ""), height=180)
            st.text_area("Execution Error", result.get("error_traceback", ""), height=180)

        with tab2:
            st.code(result.get("Python_code", ""), language="python")

        with tab3:
            st.code(result.get("Code_description", ""), language="text")

        with tab4:
            st.markdown(result.get("report", ""))
