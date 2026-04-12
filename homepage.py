import streamlit as st
import pandas as pd
import io
import requests
import concurrent.futures
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from url_utils import extract_pdf_links_from_url
from db_check_wrapper import run_extractions_with_db_check
from database import init_db, get_database_stats, fetch_all_colleges, fetch_all_for_college


# ─────────────────────────────────────────────────────────────
#  DISPLAY RESULTS — Blue accordion bars
# ─────────────────────────────────────────────────────────────

def display_results(all_results, extractors_list):

    st.markdown("### 📊 Extraction Results")
    st.markdown("")

    for name, _ in extractors_list:
        dfs = all_results.get(name, [])
        has_data = isinstance(dfs, list) and len(dfs) > 0

        with st.expander(f"📊 {name}", expanded=has_data):
            if has_data:
                try:
                    final_df = pd.concat(dfs, ignore_index=True)
                    for col in final_df.columns:
                        final_df[col] = final_df[col].astype(str)

                    st.dataframe(final_df, use_container_width=True)

                    output = io.BytesIO()
                    with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
                        final_df.to_excel(writer, index=False, sheet_name=name[:31])

                    st.download_button(
                        label=f"📥 Download {name} as Excel",
                        data=output.getvalue(),
                        file_name=f"nirf_{name.replace(' ', '_').lower()}_data.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        key=f"download_{name.replace(' ', '_')}"
                    )
                except Exception as e:
                    st.error(f"Error displaying {name}: {e}")
            else:
                st.info(f"No data extracted for **{name}**")


# ─────────────────────────────────────────────────────────────
#  HOMEPAGE
# ─────────────────────────────────────────────────────────────

def homepage(master_extractors_list):

    init_db()

    # ── Rich Hero Section ──
    stats = get_database_stats()
    colleges_count = stats.get("total_colleges", 0) if stats else 0
    categories_count = stats.get("total_categories", 0) if stats else 0
    records_count = stats.get("total_records", 0) if stats else 0

    hero_html = (
        '<div style="background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 45%,#1d4ed8 100%);'
        'border-radius:16px;padding:36px 40px 32px;margin-bottom:28px;'
        'box-shadow:0 8px 32px rgba(29,78,216,0.35);position:relative;overflow:hidden;">'

        '<div style="position:absolute;top:-40px;right:-40px;width:200px;height:200px;'
        'background:rgba(255,255,255,0.04);border-radius:50%;"></div>'
        '<div style="position:absolute;bottom:-60px;right:80px;width:140px;height:140px;'
        'background:rgba(255,255,255,0.03);border-radius:50%;"></div>'

        '<div style="display:inline-flex;align-items:center;gap:6px;'
        'background:rgba(255,255,255,0.12);border:1px solid rgba(255,255,255,0.2);'
        'border-radius:20px;padding:4px 14px;font-size:11px;font-weight:600;'
        'color:#93c5fd;letter-spacing:0.8px;text-transform:uppercase;margin-bottom:18px;">'
        '🎓 &nbsp; National Institutional Ranking Framework</div>'

        '<h1 style="color: #ffffff;font-size: 84px;font-weight: 900;margin: 0 0 20px;line-height: 1.1;letter-spacing: -1px;'
        'text-align: left;background: linear-gradient(90deg, #ffffff, #c7d2fe);-webkit-background-clip: text;-webkit-text-fill-color: transparent;">'
        'NIRF Intelligence Platform</h1>'

        '<p style="color:#bfdbfe;font-size:14px;margin:0 0 28px;line-height:1.75;max-width:640px;">'
        'Extract, analyse, and compare NIRF ranking data from institutional PDF reports. '
        'Smart caching lets you load any college\'s data instantly — no re-extraction needed.'
        '</p>'

        '<div style="display:flex;gap:12px;flex-wrap:wrap;">'

        '<div style="background:rgba(255,255,255,0.1);border:1px solid rgba(255,255,255,0.18);'
        'border-radius:10px;padding:12px 22px;text-align:center;min-width:110px;">'
        f'<div style="font-size:26px;font-weight:800;color:#ffffff;line-height:1;">{colleges_count}</div>'
        '<div style="font-size:11px;color:#93c5fd;margin-top:5px;font-weight:500;letter-spacing:0.6px;">🏛️ COLLEGES</div>'
        '</div>'

        '<div style="background:rgba(255,255,255,0.1);border:1px solid rgba(255,255,255,0.18);'
        'border-radius:10px;padding:12px 22px;text-align:center;min-width:110px;">'
        f'<div style="font-size:26px;font-weight:800;color:#ffffff;line-height:1;">{categories_count}</div>'
        '<div style="font-size:11px;color:#93c5fd;margin-top:5px;font-weight:500;letter-spacing:0.6px;">📂 CATEGORIES</div>'
        '</div>'

        '<div style="background:rgba(255,255,255,0.1);border:1px solid rgba(255,255,255,0.18);'
        'border-radius:10px;padding:12px 22px;text-align:center;min-width:110px;">'
        f'<div style="font-size:26px;font-weight:800;color:#ffffff;line-height:1;">{records_count}</div>'
        '<div style="font-size:11px;color:#93c5fd;margin-top:5px;font-weight:500;letter-spacing:0.6px;">📋 RECORDS</div>'
        '</div>'

        '<div style="background:rgba(255,255,255,0.1);border:1px solid rgba(255,255,255,0.18);'
        'border-radius:10px;padding:12px 22px;text-align:center;min-width:110px;">'
        '<div style="font-size:26px;font-weight:800;color:#ffffff;line-height:1;">11</div>'
        '<div style="font-size:11px;color:#93c5fd;margin-top:5px;font-weight:500;letter-spacing:0.6px;">📊 ANALYTICS</div>'
        '</div>'

        '</div>'
        '</div>'
    )
    st.markdown(hero_html, unsafe_allow_html=True)

    # ─────────────────────────────────────────────────────────
    #  TABS — Cached Data is PRIMARY (first / leftmost)
    # ─────────────────────────────────────────────────────────
    tab_cached, tab_new = st.tabs(["📦  Cached Data", "✨  New Extraction"])

    # ══════════════════════════════════════
    #  TAB 1 — CACHED DATA  (primary)
    # ══════════════════════════════════════
    with tab_cached:

        colleges = fetch_all_colleges()

        if not colleges:
            st.info("No cached data yet. Use **New Extraction** to process your first PDFs.")
        else:
            cc1, cc2 = st.columns([2, 1])
            with cc1:
                selected_college = st.selectbox("🏛️ College", colleges, key="home_college")
            
            college_data = fetch_all_for_college(selected_college) or {}

            years_set = set()
            for ym in college_data.values():
                if isinstance(ym, dict):
                    for yk in ym.keys():
                        years_set.add(str(yk))

            sorted_years = sorted(years_set, reverse=True) if years_set else [
                f"{y}-{str(y+1)[-2:]}" for y in range(2024, 2017, -1)
            ]

            with cc2:
                selected_year = st.selectbox("📅 Year", sorted_years, key="home_year")

            st.markdown("")

            b1, _, b2 = st.columns([2, 3, 2])
            with b1:
                load_clicked = st.button("🔍 Load Cached Data", use_container_width=True, key="home_load")
            with b2:
                clear_scope = st.selectbox(
                    "scope",
                    [f"Year: {selected_year}", "All Years"],
                    label_visibility="collapsed",
                    key="home_clear_scope"
                )
                clear_clicked = st.button("🗑️ Clear Cache", use_container_width=True, key="home_clear")

            # Clear flow
            if clear_clicked:
                st.session_state["home_clear_pending"] = {
                    "college": selected_college,
                    "year": selected_year,
                    "scope": "year" if clear_scope.startswith("Year") else "all"
                }

            pending = st.session_state.get("home_clear_pending")
            if pending and pending.get("college") == selected_college:
                st.warning(
                    f"⚠️ About to clear cache for **{selected_college}** "
                    f"({'selected year only' if pending['scope']=='year' else 'ALL years'}). "
                    "This cannot be undone."
                )
                confirm = st.checkbox("I understand and want to proceed", key="home_confirm")
                if confirm and st.button("✅ Confirm Delete", key="home_confirm_btn"):
                    from database import get_db_connection
                    conn = get_db_connection()
                    cursor = conn.cursor()
                    try:
                        if pending["scope"] == "year":
                            cursor.execute(
                                "DELETE FROM nirf_data WHERE college = ? AND year = ?",
                                (selected_college, selected_year)
                            )
                        else:
                            cursor.execute("DELETE FROM nirf_data WHERE college = ?", (selected_college,))
                        conn.commit()
                        st.success("✅ Cache cleared.")
                        del st.session_state["home_clear_pending"]
                    except Exception as e:
                        st.error(f"Error: {e}")
                    finally:
                        conn.close()

            # Load & display
            if load_clicked:
                def norm(s):
                    return ''.join(ch.lower() for ch in str(s) if ch.isalnum())

                college_keys = list(college_data.keys())
                norm_map = {k: norm(k) for k in college_keys}
                all_results = {}

                for name, _ in master_extractors_list:
                    year_map = college_data.get(name)
                    if year_map is None:
                        target = norm(name)
                        for k, nk in norm_map.items():
                            if nk == target or target in nk or nk in target:
                                year_map = college_data.get(k, {})
                                break

                    df = None
                    if isinstance(year_map, dict):
                        df = year_map.get(selected_year)
                        if df is None:
                            sel_start = str(selected_year)[:4]
                            for yk in year_map:
                                try:
                                    if str(yk).startswith(sel_start) or sel_start.startswith(str(yk)[:4]):
                                        df = year_map.get(yk)
                                        if df is not None:
                                            break
                                except Exception:
                                    continue

                    all_results[name] = [df] if df is not None else []

                display_results(all_results, master_extractors_list)

    # ══════════════════════════════════════
    #  TAB 2 — NEW EXTRACTION  (secondary)
    # ══════════════════════════════════════
    with tab_new:

        with st.form("extraction_form"):
            col1, col2 = st.columns(2)
            with col1:
                url_input = st.text_input(
                    "🔗 Enter NIRF webpage URL (optional):",
                    placeholder="https://www.nirfindia.org/..."
                )
            with col2:
                uploaded_files = st.file_uploader(
                    "📎 Upload NIRF PDF files:",
                    type="pdf",
                    accept_multiple_files=True
                )
            submit_button = st.form_submit_button(
                "✨ Run Extraction with Cache",
                use_container_width=True
            )

        if submit_button:
            if not url_input and not uploaded_files:
                st.error("❌ Please provide either a URL or upload PDF files.")
                return

            pdf_files_to_process = []

            if url_input:
                try:
                    with st.spinner("🔗 Scraping URL for PDF links..."):
                        pdf_links = extract_pdf_links_from_url(url_input)

                    if pdf_links:
                        st.success(f"✅ Found {len(pdf_links)} PDF(s)")

                        download_progress = st.progress(0)
                        download_status = st.empty()

                        def download_worker(url, timeout=20, retries=3, backoff=0.5):
                            try:
                                session = requests.Session()
                                retry = Retry(
                                    total=retries, backoff_factor=backoff,
                                    status_forcelist=[429, 500, 502, 503, 504],
                                    allowed_methods=["GET"]
                                )
                                adapter = HTTPAdapter(max_retries=retry)
                                session.mount("https://", adapter)
                                session.mount("http://", adapter)
                                resp = session.get(url, timeout=timeout)
                                resp.raise_for_status()
                                return resp.content
                            except Exception:
                                return None

                        max_workers = min(8, len(pdf_links))
                        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                            futures = [executor.submit(download_worker, link) for link in pdf_links]
                            completed = 0
                            for fut in concurrent.futures.as_completed(futures):
                                content = fut.result()
                                if content:
                                    pdf_files_to_process.append(io.BytesIO(content))
                                    completed += 1
                                download_progress.progress(completed / len(pdf_links))
                                download_status.text(f"⬇️ Downloaded {completed}/{len(pdf_links)} PDFs")

                        download_progress.empty()
                        download_status.empty()
                        st.success(f"✅ Downloaded {len(pdf_files_to_process)} of {len(pdf_links)} PDFs")

                except Exception as e:
                    st.error(f"Error scraping URL: {e}")

            if uploaded_files:
                pdf_files_to_process.extend(uploaded_files)

            if not pdf_files_to_process:
                st.error("❌ No PDFs available to process.")
                return

            with st.spinner("⏳ Processing PDFs and updating cache..."):
                all_results = run_extractions_with_db_check(
                    pdf_files_to_process,
                    master_extractors_list
                )

            st.success("✅ Extraction Complete — results cached for future use")
            display_results(all_results, master_extractors_list)

        else:
            empty_results = {name: [] for name, _ in master_extractors_list}
            display_results(empty_results, master_extractors_list)