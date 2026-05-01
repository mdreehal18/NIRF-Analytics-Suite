#!/usr/bin/env python3
"""
Test script to verify FPPP table functionality after the fix.
This simulates the workflow: upload PDF -> extract records -> check if stored in session state.
"""

import sys
import os
sys.path.append(os.path.dirname(__file__))

from ss import extract_college_record
import streamlit as st

def test_fppp_extraction():
    """Test that FPPP data is properly extracted and stored."""

    # Simulate PDF upload
    pdf_path = r'C:\Users\Pendli Thanmayee\Documents\IR-E-U-0456.pdf'

    if not os.path.exists(pdf_path):
        print(f"ERROR: PDF file not found at {pdf_path}")
        return False

    try:
        # Read PDF bytes
        with open(pdf_path, 'rb') as f:
            pdf_bytes = f.read()

        print(f"Successfully loaded PDF: {len(pdf_bytes)} bytes")

        # Extract record (this simulates what happens in Predict tab)
        record = extract_college_record(pdf_bytes, b'', 1)

        print("Extraction completed. Checking FPPP fields...")

        # Check FPPP-related fields
        fppp_fields = {
            'Sponsored Research Projects': [
                'sponsored_research_projects_3_years',
                'sponsored_research_projects_2_years',
                'sponsored_research_projects_1_year'
            ],
            'Funding Agencies': [
                'funding_agencies_3_years',
                'funding_agencies_2_years',
                'funding_agencies_1_year'
            ],
            'Consultancy Projects': [
                'consultancy_projects_3_years',
                'consultancy_projects_2_years',
                'consultancy_projects_1_year'
            ],
            'Client Organizations': [
                'client_organizations_3_years',
                'client_organizations_2_years',
                'client_organizations_1_year'
            ]
        }

        all_present = True
        for category, fields in fppp_fields.items():
            print(f"\n{category}:")
            for field in fields:
                value = record.get(field, 'NOT FOUND')
                if value == 'NOT FOUND':
                    print(f"  ❌ {field}: {value}")
                    all_present = False
                else:
                    print(f"  ✅ {field}: {value}")

        if all_present:
            print("\n🎉 SUCCESS: All FPPP fields are present in the extracted record!")
            print("The Predict tab should now properly store this data for the RP tab to display.")
            return True
        else:
            print("\n❌ FAILURE: Some FPPP fields are missing from the record.")
            return False

    except Exception as e:
        print(f"ERROR during extraction: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    print("Testing FPPP extraction functionality...")
    success = test_fppp_extraction()
    sys.exit(0 if success else 1)