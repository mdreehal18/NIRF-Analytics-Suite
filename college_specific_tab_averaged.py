import streamlit as st
import pandas as pd
import io
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def get_pdfs_from_url(url):
    """
    Fetches PDF files from a given URL and sorts them naturally
    to ensure a sequential order (e.g., file-1, file-2, ... file-10).
    """
    pdf_files = []
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=20, stream=True)
        response.raise_for_status()
        content_type = response.headers.get('content-type', '').lower()

        if 'application/pdf' in content_type:
            st.info(f"Direct PDF link found. Downloading from {url}")
            pdf_files.append(io.BytesIO(response.content))
            return pdf_files

        st.info(f"Webpage found. Scraping for PDF links at {url}")
        soup = BeautifulSoup(response.content, 'html.parser')
        
        pdf_links = []
        for a_tag in soup.find_all('a', href=True):
            href = a_tag['href']
            if href.lower().endswith('.pdf'):
                full_url = urljoin(url, href)
                if full_url not in pdf_links:
                    pdf_links.append(full_url)
        
        # --- FIX: Naturally sort the extracted links ---
        # This function helps sort strings containing numbers in a human-friendly way.
        def natural_sort_key(s):
            return [int(text) if text.isdigit() else text.lower() for text in re.split('([0-9]+)', s)]
        
        pdf_links.sort(key=natural_sort_key)
        # --- End of fix ---
        
        if not pdf_links:
            st.warning("No PDF links were found on this webpage.")
            return []

        st.success(f"Found and sorted {len(pdf_links)} unique PDF link(s). Downloading in order...")
        
        link_progress = st.progress(0)
        for i, link in enumerate(pdf_links):
            try:
                pdf_response = requests.get(link, headers=headers, timeout=20)
                pdf_response.raise_for_status()
                pdf_files.append(io.BytesIO(pdf_response.content))
                st.write(f"  - Successfully downloaded: `{link.split('/')[-1]}`")
            except requests.exceptions.RequestException as e:
                st.error(f"Failed to download PDF from {link}: {e}")
            link_progress.progress((i + 1) / len(pdf_links))
        link_progress.empty()
        return pdf_files

    except requests.exceptions.RequestException as e:
        st.error(f"Failed to access the provided URL ({url}): {e}")
        return []

def college_specific_tab(master_extractors_list):
    """
    Streamlit UI to run all extractions from URL or upload and provide a
    single, consolidated Excel report with each extraction in a separate sheet.
    """
    st.title("📄 Consolidated NIRF Data Report")
    st.info(
        "Enter a URL or upload NIRF PDFs to generate a consolidated report. "
        "All data tables will be extracted, combined, and displayed below. "
        "Download the complete dataset as a single Excel file."
    )

    with st.form(key="college_data_source_form"):
        url_input = st.text_input(
            "Enter a URL to a webpage or a direct PDF link:",
            placeholder="https://example.com/nirf-reports"
        )
        
        uploaded_files = st.file_uploader(
            "Or upload one or more NIRF PDF files here:",
            type="pdf",
            accept_multiple_files=True,
            key="consolidated_file_uploader"
        )
        
        submit_button = st.form_submit_button(label="🚀 Extract and Process Data", type="primary")

    if submit_button:
        pdf_files_to_process = []
        
        if url_input:
            with st.spinner("Fetching data from URL..."):
                pdf_files_to_process.extend(get_pdfs_from_url(url_input))
        
        if uploaded_files:
            pdf_files_to_process.extend(uploaded_files)

        if not pdf_files_to_process:
            st.error("No PDF files to process. Please provide a valid URL or upload files.")
            return

        all_results = {name: [] for name, _ in master_extractors_list}
        total_files = len(pdf_files_to_process)

        st.header(f"📊 Extracting Data from {total_files} PDF(s)...")

        progress_bar = st.progress(0, text="Starting extraction...")
        total_steps = total_files * len(master_extractors_list)
        current_step = 0

        for i, pdf_file in enumerate(pdf_files_to_process):
            for name, func in master_extractors_list:
                progress_text = f"Processing PDF {i+1}/{total_files} - Running '{name}'..."
                progress_bar.progress(current_step / total_steps, text=progress_text)
                try:
                    pdf_file.seek(0)
                    df = func(pdf_file)
                    if not df.empty:
                        all_results[name].append(df)
                except Exception as e:
                    st.error(f"Error running '{name}' on PDF {i+1}: {e}")
                current_step += 1
        progress_bar.empty()

        final_dfs = {}
        for name, df_list in all_results.items():
            if df_list:
                final_dfs[name] = pd.concat(df_list, ignore_index=True)

        if not final_dfs:
            st.warning("⚠️ No data could be extracted from the provided sources.")
            return

        st.success("✅ Extraction complete! All data has been consolidated.")

        for name, df in final_dfs.items():
            with st.expander(f"📋 Results: {name} ({len(df)} rows)", expanded=False):
                st.dataframe(df, use_container_width=True)

        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            for sheet_name, df in final_dfs.items():
                safe_sheet_name = re.sub(r'[\\/*?:"<>|]', "", sheet_name)[:31]
                df.to_excel(writer, index=False, sheet_name=safe_sheet_name)
        
        processed_data = output.getvalue()

        st.download_button(
            label="📥 Download Consolidated Report as Excel",
            data=processed_data,
            file_name="consolidated_nirf_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_consolidated_report",
            type="primary"
        )