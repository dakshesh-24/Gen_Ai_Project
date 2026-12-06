"""AI Code Review & Debugging Assistant - simple one-page Streamlit app.
Run:  streamlit run app.py
"""
import difflib
import streamlit as st

from chains import run_assistant

st.set_page_config(page_title="AI Code Review & Debugging Assistant", page_icon="🛠️")
st.title("🛠️ AI Code Review & Debugging Assistant")
st.caption("Paste your code, pick a mode, and get a local code review or bug fix (no API key required).")

col1, col2 = st.columns(2)
language = col1.selectbox("Language", ["Python", "JavaScript", "Java", "C++", "C"])
mode = col2.radio("Mode", ["Review", "Debug"], horizontal=True)

uploaded = st.file_uploader("Or upload a code file", type=["py", "js", "java", "cpp", "c", "txt"])
code = st.text_area(
    "Your code",
    value=uploaded.getvalue().decode("utf-8", errors="ignore") if uploaded else "",
    height=250,
)
error = ""
if mode == "Debug":
    error = st.text_area("Error message (optional)", height=80)

if st.button("Analyze", type="primary"):
    if not code.strip():
        st.warning("Please paste or upload some code.")
    else:
        try:
            with st.spinner("Analyzing..."):
                result = run_assistant(code, language, mode, error)
        except Exception as exc:  # keep the UI friendly
            st.error(f"Something went wrong: {exc}")
        else:
            st.subheader("Summary")
            st.write(result.get("summary", ""))
            st.caption(f"Confidence: {result.get('confidence', 'unknown')}")

            st.subheader("Issues found")
            issues = result.get("issues", [])
            if not issues:
                st.success("No issues found.")
            icons = {"high": "🔴", "medium": "🟠", "low": "🟡"}
            for item in issues:
                sev = str(item.get("severity", "low")).lower()
                line = item.get("line")
                where = f" (line {line})" if line else ""
                with st.expander(f"{icons.get(sev, '🟡')} {sev.upper()}: {item.get('problem', '')}{where}"):
                    st.markdown(f"**Why it matters:** {item.get('why', '')}")
                    st.markdown(f"**Fix:** {item.get('fix', '')}")

            st.subheader("Fixed code")
            fixed = result.get("fixed_code", "")
            st.code(fixed, language=language.lower())
            with st.expander("Show changes (diff)"):
                diff = difflib.unified_diff(
                    code.splitlines(), fixed.splitlines(), "original", "fixed", lineterm=""
                )
                st.code("\n".join(diff) or "No changes.", language="diff")

            st.info("Always test the suggested fix before using it. Your code is analyzed locally and never sent externally.")
