# Code Review & Debugging Assistant

Simple one-page Streamlit app that runs completely locally with **no API key required**. Paste or upload code, choose **Review** or **Debug**, and get a summary, a list of issues with explanations, fixed code, and a diff.

## Run
```bash
python -m venv venv
venv\Scripts\activate        # Windows  (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
streamlit run app.py
```

## Files
- `app.py` - Streamlit UI (one page)
- `chains.py` - Local AST and static-analysis review & debugging engine
- `requirements.txt` - dependencies
