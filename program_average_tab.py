import streamlit as st
import pandas as pd
import io
import re
import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin

def get_pdfs_from_url(url):
    """
    Fetches PDF files from a given URL.
    - If the URL is a direct link to a PDF, it downloads it.
    - If the URL is a webpage, it scrapes it for PDF links and downloads them.
    Returns a list of PDF files as in-memory BytesIO objects.
    """
    pdf_files = []
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'}
        response = requests.get(url, headers=headers, timeout=20, stream=True)
        response.raise_for_status()
        content_type = response.headers.get('content-type', '').lower()

        # Case 1: Direct link to a PDF file
        if 'application/pdf' in content_type:
            st.info(f"Direct PDF link found. Downloading from {url}")
            pdf_files.append(io.BytesIO(response.content))
            return pdf_files

        # Case 2: It's an HTML webpage, so scrape for PDF links
        st.info(f"Webpage found. Scraping for PDF links at {url}")
        soup = BeautifulSoup(response.content, 'html.parser')
        pdf_links = set() # Use a set to avoid duplicate links
        for a_tag in soup.find_all('a', href=True):
            href = a_tag['href']
            if href.lower().endswith('.pdf'):
                full_url = urljoin(url, href)
                pdf_links.add(full_url)
        
        if not pdf_links:
            st.warning("No PDF links were found on this webpage.")
            return []

        st.success(f"Found {len(pdf_links)} unique PDF link(s). Downloading...")
        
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


def program_average_tab(master_extractors_list):
    """
    Streamlit UI to run all extractions from URL or upload and calculate averages,
    with an exception for Median Salary data.
    """
    st.title("📊 Program-wise Average Data Report")
    st.info(
        "This tool calculates the average performance for each program across all "
        "academic years. Note: '(GMS) Median Salary Data' is presented without averaging "
        "to show year-on-year details."
    )

    # --- Use a form to batch inputs ---
    with st.form(key="data_source_form"):
        url_input = st.text_input(
            "Enter a URL to a webpage or a direct PDF link:",
            placeholder="https://example.com/nirf-reports"
        )
        
        uploaded_files = st.file_uploader(
            "Or upload one or more NIRF PDF files here:",
            type="pdf",
            accept_multiple_files=True,
            key="average_data_uploader"
        )
        
        submit_button = st.form_submit_button(label="🚀 Extract and Process Data", type="primary")

    # --- Processing Logic ---
    if submit_button:
        pdf_files_to_process = []
        
        # --- Step 1: Get PDFs from URL if provided ---
        if url_input:
            with st.spinner("Fetching data from URL..."):
                pdf_files_to_process.extend(get_pdfs_from_url(url_input))
        
        # --- Step 2: Add uploaded files ---
        if uploaded_files:
            pdf_files_to_process.extend(uploaded_files)

        if not pdf_files_to_process:
            st.error("No PDF files to process. Please provide a valid URL or upload files.")
            return
            
        # --- Step 3: Extract data from all collected PDFs ---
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

        st.success("✅ Extraction complete! Now processing reports...")

        # --- Step 4: Calculate Averages (with exception for Median Salary) ---
        processed_dfs = {}
        for name, df in final_dfs.items():
            if name == " (GMS) Median Salary Data":
                processed_dfs[name] = df
            else:
                grouping_cols = [col for col in ['CollegeName', 'CollegeCode', 'ProgramName'] if col in df.columns]
                if not grouping_cols:
                    processed_dfs[name] = df
                    continue
                numeric_cols = df.select_dtypes(include='number').columns.tolist()
                cols_to_average = [col for col in numeric_cols if col not in grouping_cols]
                if not cols_to_average:
                    processed_dfs[name] = df.groupby(grouping_cols).first().reset_index()
                    continue
                try:
                    avg_df = df.groupby(grouping_cols, as_index=False)[cols_to_average].mean()
                    for col in cols_to_average:
                        if df[col].dtype == 'float':
                            avg_df[col] = avg_df[col].round(2)
                        else:
                            avg_df[col] = avg_df[col].round().astype(int)
                    processed_dfs[name] = avg_df
                except Exception as e:
                    st.error(f"Could not average data for '{name}': {e}")
                    processed_dfs[name] = df

        # --- Step 5: Display Processed Results and Provide Download ---
        st.header("📈 Processed Data Report")
        for name, df in processed_dfs.items():
            title_prefix = "Averaged Results" if name != " (GMS) Median Salary Data" else "Results (Not Averaged)"
            with st.expander(f"📋 {title_prefix}: {name} ({len(df)} rows)", expanded=False):
                st.dataframe(df, use_container_width=True)

        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
            for sheet_name, df in processed_dfs.items():
                safe_sheet_name = re.sub(r'[\\/*?:"<>|]', "", sheet_name)[:31]
                df.to_excel(writer, index=False, sheet_name=safe_sheet_name)
        
        processed_data = output.getvalue()

        st.download_button(
            label="📥 Download Processed Report as Excel",
            data=processed_data,
            file_name="program_processed_nirf_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_processed_report",
            type="primary"
        )

