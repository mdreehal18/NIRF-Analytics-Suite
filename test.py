import sys
import pdfplumber
from io import BytesIO

# Load the PDF
with open('"C:\\Users\\Pendli Thanmayee\\Documents\\IR-E-U-0456.pdf"', 'rb') as f:
    pdf_bytes = f.read()

# Extract and inspect
from project_funding_tab import extract_project_funding_data
result_df = extract_project_funding_data(BytesIO(pdf_bytes))

print("Extracted DataFrame:")
print(result_df)
print("\nColumns:", list(result_df.columns))
print("Shape:", result_df.shape)