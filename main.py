from fastapi import FastAPI, File, UploadFile, HTTPException, Body
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, HttpUrl
import pdfplumber
import re
from typing import Dict, List, Any, Optional
import io
import os
import json
import requests
import tempfile

# Load .env file if python-dotenv is available
try:
    from dotenv import load_dotenv
    load_dotenv()
    print("✓ .env file loaded")
except ImportError:
    print("Warning: python-dotenv not installed. Install it with: pip install python-dotenv")
    pass

# Initialize Gemini if available
try:
    import google.generativeai as genai
    from PIL import Image
    
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    if GEMINI_API_KEY:
        genai.configure(api_key=GEMINI_API_KEY)
        # Try to use Gemini 1.5 Pro (or latest available Pro model)
        # Available models: gemini-1.5-pro, gemini-1.5-flash, gemini-2.0-flash-exp
        model = None
        model_names = ['gemini-2.5-pro', 'gemini-2.0-flash-exp', 'gemini-2.5-flash']
        
        for model_name in model_names:
            try:
                model = genai.GenerativeModel(model_name)
                print(f"✓ Gemini {model_name} initialized")
                break
            except Exception as e:
                continue
        
        if not model:
            print("Warning: Could not initialize any Gemini model. Using fallback regex extraction.")
            model = None
    else:
        model = None
        print("Warning: GEMINI_API_KEY not set in environment. Using fallback regex extraction.")
except ImportError:
    model = None
    print("Warning: google-generativeai not installed. Using fallback regex extraction.")

app = FastAPI(title="Mill Test Report Parser API", version="1.0.0")

# Add CORS middleware for cross-origin requests
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify allowed origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request model for URL input
class PDFUrlRequest(BaseModel):
    url: str
    
    class Config:
        schema_extra = {
            "example": {
                "url": "https://weboetestblobstorage.blob.core.windows.net/ppmtl/MTR/PDF/ASI1071489-1000613466-0008139459.PDF"
            }
        }


def extract_with_gemini(pdf_path: str) -> List[Dict[str, Any]]:
    """
    Extract heat numbers and chemical compositions using Gemini AI.
    """
    if not model:
        raise Exception("GEMINI_API_KEY not set. Please set it as an environment variable.")
    
    try:
        # Read PDF and convert pages to images
        with pdfplumber.open(pdf_path) as pdf:
            # Extract text from all pages first
            full_text = ""
            for page in pdf.pages:
                full_text += page.extract_text() or ""
            
            # Create prompt for Gemini
            prompt = """You are analyzing a Mill Test Report (MTR) PDF from a steel manufacturer. Your task is to extract heat numbers and their corresponding chemical compositions.

INSTRUCTIONS:
1. Find all heat numbers in the document. Heat numbers can appear in various formats:
   - 1861T6, 1861T6-52, 1861T6-53
   - V09859, V09866 (alphanumeric codes)
   - May include symbols like * or + after them (ignore these symbols)
   - Look for columns labeled "Heat No.", "제강번호", "Heat Number", etc.

2. For each heat number, extract the chemical composition values. Look for a table or section that shows:
   - Heat number in one column/row
   - Chemical element symbols in header row: C, Sn, Mn, P, S, Si, Cr, Ni, Cu, Mo, Al, Nb, V, B, Ti, N, Ca, Sol-Al, PCM
   - Corresponding numeric values for each element in the same row as the heat number

3. IMPORTANT - Handle unit multipliers:
   - Some reports have unit multipliers (x100, x1,000, x10,000, x100,000)
   - If you see a "Unit" row with multipliers (2, 3, 4, 5), apply the conversion:
     * Unit 2: divide by 100
     * Unit 3: divide by 1,000
     * Unit 4: divide by 10,000
     * Unit 5: divide by 100,000
   - Example: If C shows 1,627 with Unit 4, the actual value is 1,627 / 10,000 = 0.1627
   - If no unit multipliers are present, use the values as-is

4. Extract these chemical elements if present:
   C, Sn, Mn, P, S, Si, Cr, Ni, Cu, Mo, Al, Nb, V, B, Ti, N, Ca, Sol-Al, PCM

5. Return the data in this EXACT JSON format (no markdown, no code blocks):
{
  "heats": [
    {
      "heat_number": "V09859",
      "chemical_composition": {
        "C": 0.1627,
        "Si": 0.008,
        "Mn": 1.264,
        "P": 0.0126,
        "S": 0.0036,
        "Cr": 0.04,
        "Ni": 0.02,
        "Cu": 0.019,
        "Nb": 0.018,
        "V": 0.002,
        "Al": 0.035
      }
    }
  ]
}

IMPORTANT:
- Only include chemical elements that have actual numeric values in the document
- Heat numbers should be cleaned (remove *, +, and other symbols)
- All numeric values should be floats in percentage format (e.g., 0.05 means 0.05%, 1.264 means 1.264%)
- Apply unit conversions if unit multipliers are present
- Return ONLY valid JSON, no explanations, no markdown formatting

Here is the extracted text from the PDF:
"""
            
            # Try to use text extraction first (faster and cheaper)
            try:
                response = model.generate_content(prompt + full_text[:50000])  # Limit text length
                response_text = response.text.strip()
                
                # Clean response - remove markdown code blocks if present
                if "```json" in response_text:
                    response_text = response_text.split("```json")[1].split("```")[0].strip()
                elif "```" in response_text:
                    response_text = response_text.split("```")[1].split("```")[0].strip()
                
                # Try to extract JSON if wrapped in other text
                json_match = re.search(r'\{[\s\S]*"heats"[\s\S]*\}', response_text)
                if json_match:
                    response_text = json_match.group(0)
                
                # Parse JSON response
                try:
                    data = json.loads(response_text)
                    results = []
                    
                    if "heats" in data:
                        for heat_data in data["heats"]:
                            if "heat_number" in heat_data and "chemical_composition" in heat_data:
                                # Clean heat number
                                heat_num = str(heat_data["heat_number"]).strip().strip('*+')
                                # Ensure chemical_composition is a dict
                                chem_comp = heat_data["chemical_composition"]
                                if isinstance(chem_comp, dict):
                                    # Filter out non-numeric values
                                    clean_chem = {}
                                    for element, value in chem_comp.items():
                                        if isinstance(value, (int, float)):
                                            clean_chem[element] = float(value)
                                        elif isinstance(value, str):
                                            try:
                                                clean_chem[element] = float(value)
                                            except ValueError:
                                                pass
                                    
                                    if clean_chem:
                                        results.append({
                                            "heat_number": heat_num,
                                            "chemical_composition": clean_chem
                                        })
                    
                    if results:
                        return results
                except json.JSONDecodeError as e:
                    print(f"JSON parsing error: {e}")
                    print(f"Response text: {response_text[:500]}")
                    raise Exception(f"Failed to parse Gemini response as JSON: {str(e)}")
            except Exception as e:
                print(f"Text-based extraction failed: {e}, trying image-based...")
            
            # Fallback: Convert PDF pages to images and use vision model
            results = []
            with pdfplumber.open(pdf_path) as pdf:
                for page_num, page in enumerate(pdf.pages[:5]):  # Limit to first 5 pages
                    try:
                        # Convert page to image
                        im = page.to_image(resolution=200)
                        img_bytes = io.BytesIO()
                        im.save(img_bytes, format='PNG')
                        img_bytes.seek(0)
                        
                        # Use Gemini vision
                        vision_prompt = """Analyze this Mill Test Report (MTR) page image. Extract all heat numbers and their corresponding chemical compositions.

INSTRUCTIONS:
1. Find all heat numbers (formats can vary: 1861T6, V09859, etc. - ignore * and + symbols)
2. For each heat number, find the chemical composition table/row
3. Extract values for these elements: C, Sn, Mn, P, S, Si, Cr, Ni, Cu, Mo, Al, Nb, V, B, Ti, N, Ca, Sol-Al, PCM
4. IMPORTANT - Apply unit conversions if you see unit multipliers:
   - Unit 2: divide by 100
   - Unit 3: divide by 1,000
   - Unit 4: divide by 10,000
   - Unit 5: divide by 100,000
5. Return ONLY valid JSON in this format (no markdown):
{
  "heats": [
    {
      "heat_number": "V09859",
      "chemical_composition": {"C": 0.1627, "Si": 0.008, "Mn": 1.264, "P": 0.0126, ...}
    }
  ]
}

Return ONLY the JSON object, no explanations. All values should be in percentage format (floats)."""
                        
                        img = Image.open(img_bytes)
                        response = model.generate_content([vision_prompt, img])
                        response_text = response.text.strip()
                        
                        # Clean and parse
                        if "```json" in response_text:
                            response_text = response_text.split("```json")[1].split("```")[0].strip()
                        elif "```" in response_text:
                            response_text = response_text.split("```")[1].split("```")[0].strip()
                        
                        # Try to extract JSON if wrapped in other text
                        json_match = re.search(r'\{[\s\S]*"heats"[\s\S]*\}', response_text)
                        if json_match:
                            response_text = json_match.group(0)
                        
                        try:
                            data = json.loads(response_text)
                            if "heats" in data:
                                for heat_data in data["heats"]:
                                    if "heat_number" in heat_data and "chemical_composition" in heat_data:
                                        heat_num = str(heat_data["heat_number"]).strip().strip('*+')
                                        chem_comp = heat_data["chemical_composition"]
                                        if isinstance(chem_comp, dict):
                                            clean_chem = {}
                                            for element, value in chem_comp.items():
                                                if isinstance(value, (int, float)):
                                                    clean_chem[element] = float(value)
                                                elif isinstance(value, str):
                                                    try:
                                                        clean_chem[element] = float(value)
                                                    except ValueError:
                                                        pass
                                            
                                            if clean_chem:
                                                results.append({
                                                    "heat_number": heat_num,
                                                    "chemical_composition": clean_chem
                                                })
                        except json.JSONDecodeError:
                            print(f"Failed to parse JSON from page {page_num}")
                            continue
                    except Exception as e:
                        print(f"Error processing page {page_num}: {e}")
                        continue
            
            # Remove duplicates
            seen_heats = set()
            unique_results = []
            for result in results:
                heat_num = result["heat_number"]
                if heat_num not in seen_heats:
                    seen_heats.add(heat_num)
                    unique_results.append(result)
            
            return unique_results
            
    except Exception as e:
        raise Exception(f"Error processing PDF with Gemini: {str(e)}")


def extract_heat_numbers_and_chemistry(pdf_path: str) -> List[Dict[str, Any]]:
    """
    Extract heat numbers and their chemical compositions from a Mill Test Report PDF.
    
    Returns a list of dictionaries, each containing a heat number and its chemical composition.
    """
    results = []
    
    try:
        with pdfplumber.open(pdf_path) as pdf:
            full_text = ""
            tables = []
            
            # Extract text and tables from all pages
            for page in pdf.pages:
                page_text = page.extract_text() or ""
                full_text += page_text
                page_tables = page.extract_tables()
                if page_tables:
                    tables.extend(page_tables)
            
            # Chemical elements we're looking for (in order they typically appear)
            chemical_elements = ['C', 'Sn', 'Mn', 'P', 'S', 'Si', 'Cr', 'Ni', 'Cu', 
                               'Mo', 'Al', 'Nb', 'V', 'B', 'Ti', 'N', 'Ca']
            
            # Process tables to find chemical composition data
            for table in tables:
                if not table or len(table) < 2:
                    continue
                
                # Look for header row with chemical elements or "Heat No." indicator
                header_row_idx = None
                heat_col_idx = None
                
                for idx, row in enumerate(table):
                    if not row:
                        continue
                    
                    # Check for "Heat No." or similar header
                    row_str = ' '.join([str(cell) if cell else '' for cell in row]).upper()
                    if 'HEAT' in row_str and ('NO' in row_str or 'NUMBER' in row_str):
                        header_row_idx = idx
                        # Find which column has the heat number header
                        for col_idx, cell in enumerate(row):
                            if cell and 'heat' in str(cell).lower():
                                heat_col_idx = col_idx
                        break
                    
                    # Check if row contains chemical element headers
                    element_count = sum(1 for cell in row if cell and str(cell).strip() in chemical_elements)
                    if element_count >= 3:  # At least 3 elements to be considered a header
                        header_row_idx = idx
                        break
                
                if header_row_idx is None:
                    continue
                
                header_row = table[header_row_idx]
                
                # Find column indices for each element
                element_columns = {}
                for col_idx, cell in enumerate(header_row):
                    if cell:
                        cell_clean = str(cell).strip()
                        # Handle cases where cell might be "C", "Sn", etc.
                        if cell_clean in chemical_elements:
                            element_columns[cell_clean] = col_idx
                
                # If we didn't find elements in header, try to infer from position
                # (sometimes headers are in a different row or format)
                if not element_columns and len(header_row) > 5:
                    # Assume elements start after heat number column
                    start_col = heat_col_idx + 1 if heat_col_idx is not None else 0
                    for i, element in enumerate(chemical_elements):
                        col_idx = start_col + i
                        if col_idx < len(header_row):
                            element_columns[element] = col_idx
                
                # Process data rows (rows after header)
                for row_idx in range(header_row_idx + 1, len(table)):
                    row = table[row_idx]
                    if not row:
                        continue
                    
                    # Skip if row is mostly empty
                    if sum(1 for cell in row if cell and str(cell).strip()) < 3:
                        continue
                    
                    heat_in_row = None
                    chemistry = {}
                    
                    # Extract heat number
                    if heat_col_idx is not None and heat_col_idx < len(row):
                        heat_cell = row[heat_col_idx]
                        if heat_cell:
                            heat_str = str(heat_cell).strip()
                            # Clean heat number (remove *, +, and trailing dashes/numbers)
                            heat_match = re.search(r'([A-Z0-9]+[T0-9]+[A-Z0-9]*)', heat_str)
                            if heat_match:
                                heat_in_row = heat_match.group(1)
                    else:
                        # Try to find heat number in first column
                        if row[0]:
                            heat_str = str(row[0]).strip()
                            heat_match = re.search(r'([A-Z0-9]+[T0-9]+[A-Z0-9]*)[\*\+]?', heat_str)
                            if heat_match:
                                heat_in_row = heat_match.group(1)
                    
                    # Extract chemical composition values
                    for element, col_idx in element_columns.items():
                        if col_idx < len(row):
                            cell = row[col_idx]
                            if cell:
                                cell_str = str(cell).strip()
                                # Extract numeric value (handles formats like "0.05", "0.0010", etc.)
                                numeric_match = re.search(r'(\d+\.?\d*)', cell_str)
                                if numeric_match:
                                    try:
                                        value = float(numeric_match.group(1))
                                        # Only add if value is reasonable (not a year or large number)
                                        if 0 <= value <= 100:
                                            chemistry[element] = value
                                    except (ValueError, OverflowError):
                                        pass
                    
                    # Only add if we have both heat number and at least some chemistry data
                    if heat_in_row and len(chemistry) >= 3:
                        results.append({
                            "heat_number": heat_in_row,
                            "chemical_composition": chemistry
                        })
            
            # If we didn't find data in tables, try text-based extraction
            if not results:
                # Look for patterns like "Heat No. 1861T6" followed by chemical data
                lines = full_text.split('\n')
                current_heat = None
                current_chemistry = {}
                
                for i, line in enumerate(lines):
                    # Check for heat number pattern
                    heat_match = re.search(r'(?:Heat\s+No\.?\s*:?\s*)?([A-Z0-9]+[T0-9]+[A-Z0-9]*)[\*\+]?', line, re.IGNORECASE)
                    if heat_match:
                        # Save previous heat if exists
                        if current_heat and current_chemistry:
                            results.append({
                                "heat_number": current_heat,
                                "chemical_composition": current_chemistry.copy()
                            })
                        current_heat = heat_match.group(1)
                        current_chemistry = {}
                    
                    # Look for chemical element values in current line
                    for element in chemical_elements:
                        # Pattern: "C 0.05" or "C: 0.05" or "C    0.05"
                        pattern = rf'\b{re.escape(element)}\s*[:\s]+\s*(\d+\.?\d*)'
                        match = re.search(pattern, line, re.IGNORECASE)
                        if match:
                            try:
                                value = float(match.group(1))
                                if 0 <= value <= 100:
                                    current_chemistry[element] = value
                            except ValueError:
                                pass
                
                # Add last heat if exists
                if current_heat and current_chemistry:
                    results.append({
                        "heat_number": current_heat,
                        "chemical_composition": current_chemistry
                    })
            
            # Remove duplicates based on heat number (keep first occurrence)
            seen_heats = set()
            unique_results = []
            for result in results:
                heat_num = result["heat_number"]
                if heat_num not in seen_heats:
                    seen_heats.add(heat_num)
                    unique_results.append(result)
            
            return unique_results
            
    except Exception as e:
        raise Exception(f"Error processing PDF: {str(e)}")


def download_pdf_from_url(url: str) -> str:
    """
    Download PDF from URL and save to temporary file.
    Returns the path to the temporary file.
    """
    try:
        # Download the PDF
        response = requests.get(url, timeout=60, stream=True)
        response.raise_for_status()
        
        # Validate content type
        content_type = response.headers.get('content-type', '').lower()
        if 'pdf' not in content_type and not url.lower().endswith('.pdf'):
            raise HTTPException(
                status_code=400,
                detail=f"URL does not point to a PDF file. Content-Type: {content_type}"
            )
        
        # Create temporary file
        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix='.pdf')
        temp_path = temp_file.name
        
        # Write downloaded content to temp file
        for chunk in response.iter_content(chunk_size=8192):
            temp_file.write(chunk)
        temp_file.close()
        
        # Validate file is not empty
        if os.path.getsize(temp_path) == 0:
            os.remove(temp_path)
            raise HTTPException(status_code=400, detail="Downloaded file is empty")
        
        return temp_path
        
    except requests.exceptions.RequestException as e:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to download PDF from URL: {str(e)}"
        )
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error downloading PDF: {str(e)}"
        )


@app.post("/extract-chemistry")
async def extract_chemistry(request: PDFUrlRequest):
    """
    Extract heat numbers and chemical compositions from a PDF file URL (e.g., Azure Blob Storage).
    
    **Request Body (JSON):**
    ```json
    {
        "url": "https://weboetestblobstorage.blob.core.windows.net/ppmtl/MTR/PDF/file.pdf"
    }
    ```
    
    Returns JSON with heat numbers and their chemical compositions.
    """
    url = request.url.strip()
    
    # Validate URL
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")
    
    if not url.lower().endswith('.pdf') and '.pdf' not in url.lower():
        raise HTTPException(
            status_code=400,
            detail="URL must point to a PDF file"
        )
    
    temp_path = None
    try:
        # Download PDF from URL
        print(f"Downloading PDF from: {url}")
        temp_path = download_pdf_from_url(url)
        
        file_size = os.path.getsize(temp_path)
        print(f"Downloaded PDF ({file_size} bytes)")
        
        # Extract data using Gemini if available, otherwise fallback to regex
        if model:
            try:
                results = extract_with_gemini(temp_path)
            except Exception as e:
                # Fallback to regex-based extraction
                print(f"Gemini extraction failed: {e}, using fallback method")
                results = extract_heat_numbers_and_chemistry(temp_path)
        else:
            results = extract_heat_numbers_and_chemistry(temp_path)
        
        # Clean up temp file
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception as e:
                print(f"Warning: Could not remove temp file: {e}")
        
        if not results:
            return JSONResponse(
                status_code=200,
                content={
                    "success": True,
                    "message": "No heat numbers or chemical composition found in PDF",
                    "data": []
                }
            )
        
        # Extract filename from URL
        filename = url.split('/')[-1] if '/' in url else url
        
        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "filename": filename,
                "url": url,
                "heat_count": len(results),
                "data": results
            }
        )
        
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        import traceback
        error_details = str(e)
        print(f"Error processing PDF: {error_details}")
        print(traceback.format_exc())
        
        # Clean up temp file on error
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except:
                pass
        
        raise HTTPException(status_code=500, detail=f"Error processing PDF: {error_details}")


@app.get("/")
async def root():
    """Health check endpoint."""
    return {
        "message": "Mill Test Report Parser API",
        "version": "1.0.0",
        "endpoints": {
            "POST /extract-chemistry": "Extract heat numbers and chemical compositions from a PDF URL (e.g., Azure Blob Storage)"
        },
        "request_format": {
            "url": "https://example.com/path/to/file.pdf"
        }
    }


if __name__ == "__main__":
    import uvicorn
    # Cloud Run sets PORT environment variable automatically
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
