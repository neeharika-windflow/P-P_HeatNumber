# Mill Test Report Parser API

A FastAPI-based backend service that extracts heat numbers and chemical compositions from Mill Test Report PDFs.

## Features

- Extracts heat numbers from PDF documents
- Extracts chemical composition data for each heat number
- Returns structured JSON response
- RESTful API endpoint for easy integration

## Installation

1. Install Python dependencies:
```bash
pip install -r requirements.txt
```

2. Set up Gemini API key (recommended for best accuracy):

**Option 1: Using .env file (recommended)**
```bash
cp .env.example .env
# Then edit .env and add your API key
```

**Option 2: Environment variable**
```bash
export GEMINI_API_KEY="your-api-key-here"
```

To get a Gemini API key:
1. Go to https://makersuite.google.com/app/apikey or https://aistudio.google.com/app/apikey
2. Create a new API key
3. Copy and add it to your `.env` file or set as environment variable

**Note:** 
- The API will automatically use Gemini AI for extraction if the API key is set, providing much better accuracy
- If no API key is set, it falls back to regex-based extraction (less accurate but still functional)
- Gemini 1.5 Flash is used for fast and cost-effective processing

## Running the API

```bash
python main.py
```

Or using uvicorn directly:
```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`

## API Endpoints

### POST /extract-chemistry

Upload a PDF file to extract heat numbers and chemical compositions.

**Request:**
- Method: POST
- Content-Type: multipart/form-data
- Body: PDF file (form field: `file`)

**Response:**
```json
{
  "success": true,
  "filename": "example.pdf",
  "heat_count": 1,
  "data": [
    {
      "heat_number": "1861T6",
      "chemical_composition": {
        "C": 0.05,
        "Mn": 0.88,
        "P": 0.006,
        "S": 0.003,
        "Si": 0.190,
        "Al": 0.032,
        "Nb": 0.039,
        ...
      }
    }
  ]
}
```

### GET /

Health check endpoint that returns API information.

## Example Usage

### Using cURL

```bash
curl -X POST "http://localhost:8000/extract-chemistry" \
  -H "accept: application/json" \
  -H "Content-Type: multipart/form-data" \
  -F "file=@path/to/your/file.pdf"
```

### Using Python

```python
import requests

url = "http://localhost:8000/extract-chemistry"
files = {"file": open("path/to/your/file.pdf", "rb")}
response = requests.post(url, files=files)
print(response.json())
```

### Using JavaScript/Fetch

```javascript
const formData = new FormData();
formData.append('file', fileInput.files[0]);

fetch('http://localhost:8000/extract-chemistry', {
  method: 'POST',
  body: formData
})
.then(response => response.json())
.then(data => console.log(data));
```

### Using the Test Script

A simple test script is included for quick testing:

```bash
python test_api.py path/to/your/file.pdf
```

Example:
```bash
python test_api.py ASI1071383-1000613419-0008139459.PDF
```

## API Documentation

Once the server is running, you can access:
- Interactive API docs: `http://localhost:8000/docs`
- Alternative docs: `http://localhost:8000/redoc`

## Notes

- The API extracts heat numbers that match patterns like "1861T6", "1861T6-52", etc.
- Chemical composition includes elements: C, Sn, Mn, P, S, Si, Cr, Ni, Cu, Mo, Al, Nb, V, B, Ti, N, Ca
- The parser handles both table-based and text-based PDF formats
- Duplicate heat numbers are automatically removed

## Deployment to Google Cloud Run

### Prerequisites

1. Install Google Cloud SDK (gcloud CLI):
   ```bash
   # macOS
   brew install google-cloud-sdk
   
   # Or download from: https://cloud.google.com/sdk/docs/install
   ```

2. Authenticate with GCP:
   ```bash
   gcloud auth login
   gcloud config set project YOUR_PROJECT_ID
   ```

3. Enable required APIs:
   ```bash
   gcloud services enable run.googleapis.com
   gcloud services enable cloudbuild.googleapis.com
   ```

### Deploy to Cloud Run

1. **Build and deploy from source** (recommended):
   ```bash
   gcloud run deploy mill-test-parser-api \
     --source . \
     --platform managed \
     --region us-central1 \
     --allow-unauthenticated \
     --set-env-vars GEMINI_API_KEY=your-gemini-api-key-here \
     --memory 2Gi \
     --timeout 300 \
     --max-instances 10
   ```

2. **Alternative: Deploy with a pre-built container**:
   ```bash
   # Build the container
   docker build -t gcr.io/YOUR_PROJECT_ID/mill-test-parser-api .
   
   # Push to Google Container Registry
   docker push gcr.io/YOUR_PROJECT_ID/mill-test-parser-api
   
   # Deploy to Cloud Run
   gcloud run deploy mill-test-parser-api \
     --image gcr.io/YOUR_PROJECT_ID/mill-test-parser-api \
     --platform managed \
     --region us-central1 \
     --allow-unauthenticated \
     --set-env-vars GEMINI_API_KEY=your-gemini-api-key-here \
     --memory 2Gi \
     --timeout 300
   ```

### Environment Variables

Set environment variables in Cloud Run:

```bash
# Update environment variable
gcloud run services update mill-test-parser-api \
  --update-env-vars GEMINI_API_KEY=your-new-key \
  --region us-central1
```

Or set via Cloud Console:
1. Go to Cloud Run → Select your service
2. Click "Edit & Deploy New Revision"
3. Go to "Variables & Secrets" tab
4. Add `GEMINI_API_KEY` as an environment variable

### Configuration Options

- **Memory**: Set to `2Gi` or higher for PDF processing (default: 512Mi)
- **Timeout**: Set to `300s` (5 minutes) for large PDFs (default: 300s)
- **CPU**: Allocated automatically based on memory
- **Concurrency**: Default is 80 requests per instance

### Testing the Deployed API

After deployment, you'll get a URL like:
```
https://mill-test-parser-api-xxxxx-uc.a.run.app
```

Test the API:
```bash
curl -X POST "https://mill-test-parser-api-xxxxx-uc.a.run.app/extract-chemistry" \
  -H "accept: application/json" \
  -H "Content-Type: multipart/form-data" \
  -F "file=@path/to/your/file.pdf"
```

Or use the test script (update the URL):
```bash
python test_api.py your-file.pdf
# Update test_api.py with your Cloud Run URL
```

### Monitoring

- View logs: `gcloud run services logs read mill-test-parser-api --region us-central1`
- View metrics in Cloud Console: Cloud Run → Your Service → Metrics
- Set up alerts for errors and latency

### Cost Optimization

- Cloud Run charges only for:
  - Request processing time
  - Memory allocated
  - CPU time used
- Set `--min-instances 0` to scale to zero when not in use
- Adjust `--max-instances` based on expected load
