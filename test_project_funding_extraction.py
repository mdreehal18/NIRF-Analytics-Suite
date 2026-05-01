"""
Debug script to verify project funding data extraction and aggregation.
Upload a test PDF and check what values are being extracted and how they're aggregated.
"""
import streamlit as st
import pandas as pd
from project_funding_tab import extract_project_funding_data
from ss import get_data_value, _parse_numeric_value

st.set_page_config(page_title="Project Funding Debug", layout="wide")
st.title("🔍 Project Funding Extraction Debug")

uploaded_file = st.file_uploader("Upload a NIRF PDF", type=['pdf'])

if uploaded_file:
    st.subheader("1️⃣ Raw Extracted DataFrame")
    funding_df = extract_project_funding_data(uploaded_file)
    
    if not funding_df.empty:
        st.dataframe(funding_df, use_container_width=True)
        st.write("**DataFrame Info:**")
        st.write(f"Shape: {funding_df.shape}")
        st.write(f"Columns: {list(funding_df.columns)}")
        st.write(f"Data types:\n{funding_df.dtypes}")
        
        # Show raw values
        st.subheader("2️⃣ Individual Column Values")
        for col in ['Total no. of Sponsored research Projects', 
                    'Total Amount Received (Sponsored)',
                    'Total no. of Consultancy Projects',
                    'Total Amount Received (Consultancy)',
                    'No. of Funding Agencies',
                    'No. of Client Organisations']:
            if col in funding_df.columns:
                st.write(f"\n**{col}:**")
                st.write(funding_df[col].tolist())
        
        # Test get_data_value aggregation
        st.subheader("3️⃣ Aggregation via get_data_value()")
        
        test_cases = [
            ('Total no. of Sponsored research Projects', 'avg'),
            ('Total no. of Sponsored research Projects', 'sum'),
            ('Total no. of Sponsored research Projects', 'first'),
            ('Total Amount Received (Sponsored)', 'first'),
            ('Total Amount Received (Sponsored)', 'avg'),
            ('Total no. of Consultancy Projects', 'avg'),
            ('No. of Funding Agencies', 'avg'),
            ('No. of Client Organisations', 'avg'),
        ]
        
        results = []
        for col_name, operation in test_cases:
            result = get_data_value(funding_df, [col_name], operation=operation)
            results.append({
                'Column': col_name,
                'Operation': operation,
                'Result': result
            })
        
        st.dataframe(pd.DataFrame(results), use_container_width=True)
        
        # Test _parse_numeric_value
        st.subheader("4️⃣ _parse_numeric_value() Conversions")
        test_values = ["794", "694", "569", "9563L", "5896L", "5046L", "122", "110", "107"]
        conversion_results = []
        for val in test_values:
            parsed = _parse_numeric_value(val)
            conversion_results.append({
                'Input': val,
                'Parsed Output': parsed,
                'Type': type(parsed).__name__
            })
        st.dataframe(pd.DataFrame(conversion_results), use_container_width=True)
    else:
        st.warning("No funding data extracted from PDF")
else:
    st.info("Upload a PDF to debug the extraction")
