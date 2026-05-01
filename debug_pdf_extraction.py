"""
Test script to debug project funding extraction from NIRF PDFs
"""
import os
import sys
import pandas as pd
from io import BytesIO

def test_project_funding_extraction(pdf_path):
    """Test the project funding extraction with a specific PDF file"""

    # Check if file exists
    if not os.path.exists(pdf_path):
        print(f"❌ File not found: {pdf_path}")
        return

    print(f"📄 Testing with PDF: {pdf_path}")
    print(f"📏 File size: {os.path.getsize(pdf_path)} bytes")

    try:
        # Import the extraction function
        from project_funding_tab import extract_project_funding_data
        print("✅ Extraction function imported successfully")

        # Read the PDF file
        with open(pdf_path, 'rb') as f:
            pdf_bytes = f.read()

        print(f"📖 PDF loaded, {len(pdf_bytes)} bytes")

        # Extract data
        result_df = extract_project_funding_data(BytesIO(pdf_bytes))

        if result_df.empty:
            print("❌ No data extracted from PDF")
            return

        print("✅ Extraction successful!")
        print(f"📊 Shape: {result_df.shape}")
        print(f"📋 Columns: {list(result_df.columns)}")
        print("\n📈 Data preview:")
        print(result_df.to_string())

        # Check for specific columns
        expected_cols = [
            'Total no. of Sponsored research Projects',
            'No. of Funding Agencies',
            'Total Amount Received (Sponsored)',
            'Total no. of Consultancy Projects',
            'No. of Client Organisations',
            'Total Amount Received (Consultancy)'
        ]

        print("\n🔍 Checking for expected columns:")
        for col in expected_cols:
            if col in result_df.columns:
                values = result_df[col].dropna().tolist()
                print(f"✅ {col}: {values}")
            else:
                print(f"❌ {col}: NOT FOUND")

    except Exception as e:
        print(f"❌ Error during extraction: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    # Try different possible paths
    possible_paths = [
        r"C:\Users\Pendli Thanmayee\Documents\IR-E-U-0456.pdf",
        r"C:\Users\Pendli Thanmayee\Documents\NIRF-SCORES\IR-E-U-0456.pdf",
        r"C:\Users\Pendli Thanmayee\Documents\NIRF-SCORES\NIRF-PRODUCTION-\IR-E-U-0456.pdf",
        "IR-E-U-0456.pdf"  # Current directory
    ]

    print("🔍 Looking for PDF file...")
    found_path = None
    for path in possible_paths:
        if os.path.exists(path):
            found_path = path
            break

    if found_path:
        test_project_funding_extraction(found_path)
    else:
        print("❌ PDF file not found in any of these locations:")
        for path in possible_paths:
            print(f"   - {path}")
        print("\n💡 Please ensure the PDF file exists and update the path in the script.")